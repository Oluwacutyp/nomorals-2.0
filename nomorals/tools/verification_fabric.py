"""Verification fabric: contract/property/fuzz/mutation proof
harness over registry tools.

Distinct from its neighbours by design: graph-declaration census
derives dimensions, schema-vs-handler census checks agreement,
and verification_matrix records what humans claim was verified.
This organ *runs* proof: deterministic schema-generated cases,
property runs, argument fuzzing expecting typed refusal, contract
mutation scoring of the harness itself, failure minimization, and
hash-chained receipts.

Proof provenance is derived internally, never caller-supplied:
``fixture`` for an injected spec/runner, ``live`` only for a tool
resolved from the live registry and executed through
``ToolRegistry.call`` with an explicit read-only grant, and
``unknown`` for static checks and refused execution. Receipts bind
the spec, implementation identity, requested bounds, cases and
result digests; a chain is internally consistent and tamper-
detecting only against an externally anchored chain head — anyone
can recompute a bare hash, so no stronger claim is made.

Execution is earned, never assumed from declarations alone. A tool
must declare read-only, a local read capability rung on every
action, no confirmation, ``needs_brain=False``, no mutating
effects, and not be deprecated or this organ itself. Live
execution additionally requires an explicit allowlist entry or an
author opt-in (``metadata["verification"]["execute"] is True``).
Bounds are total, not per-case: one wall-clock budget per action,
execution stops after the first timeout (at most one abandoned
worker thread), and result size is bounded during encoding.

The sweep walks the registry in deterministic name order under an
explicit cap (refused, never clamped): every selected tool gets a
contract check, only safety-eligible tools execute (live: only
allowlisted/opted-in, through registry dispatch), and the rest
stay contract-only with proof unknown. The sweep deadline is a
hard budget shared by every case call, and ledger capacity for
the whole selection is reserved before anything executes, so a
cap refusal never leaves partial execution behind. The proof
ledger is append-only within a process — import is extend-only
and cannot roll history back or swap in a divergent chain — and
hash-chained with an UNKEYED sha256: that detects edits that do
not rehash, it does not authenticate origin, so entries are
recorded claims, never signed proof, and every surface says so.
Stale-proof paydown plans deterministic batches from stale/no-proof
debt and executes only safety-eligible tools (live: only
allowlisted/opted-in, through registry dispatch); a tool leaves
debt only on an executed ``passed`` entry bound to the current
contract. Contract-only, findings, and deadline outcomes remain
named debt: freshness requires latest outcome ``passed`` at a
proven level (fixture/live), current contract hash, and an
in-age, non-future timestamp — a fresh timestamp alone is
never proof.

The live registry proof sweep resolves the real registry itself
(``names()``/``get()``, failed modules named instead of a partial
registry presented whole), binds each selected tool to its
resolved handler identity, and executes only eligible handlers
under cap/offset/deadline bounds — live only for allowlisted or
author-opted-in tools through registry dispatch, fixture for an
injected registry, never relabeled, injected specs refused on
the live surface. Per-case capability rungs are guarded: a case
whose declared ``capability_for`` rung is not a local read rung
is skipped by name, never executed to earn proof, and an
all-guarded tool earns no proof at all.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import inspect
import json
import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable

MAX_CASES = 64
MAX_DEADLINE_S = 30
MAX_TOTAL_BUDGET_S = 60
DEFAULT_TOTAL_BUDGET_S = 30
MAX_RESULT_BYTES = 262_144
MAX_STRING = 512
MAX_SWEEP_TOOLS = 2048
DEFAULT_LIVE_SWEEP_CAP = 128
MAX_SWEEP_DEADLINE_S = 300
MAX_LEDGER_ENTRIES = 100_000
MAX_PROOF_AGE_S = 315_360_000
LEDGER_FORMAT = "verification-fabric-proof-ledger/1"
SWEEP_OUTCOMES = ("passed", "findings", "contract_findings",
                  "contract_only", "deadline_skipped",
                  "deadline_exceeded")
# Outcomes that mean the tool actually ran; every other outcome
# must carry proof_level unknown, in rows and ledger alike.
EXECUTED_OUTCOMES = frozenset({"passed", "findings",
                               "deadline_exceeded"})
LEDGER_INTEGRITY = ("unkeyed sha256 hash chain: detects edits "
                    "that do not rehash, does not authenticate "
                    "origin; entries are recorded claims, not "
                    "signed proof")
# How far ahead of this process's clock a ledger timestamp may
# sit before it reads as forged rather than skewed.
MAX_CLOCK_SKEW_S = 300
RECEIPT_VERSION = 2

#: Local read rungs only. Network egress (net.out, social.read,
#: stream.read, anime.lookup) is not inherently safe to fuzz with
#: generated arguments, and verify.run is this organ's own rung.
READ_CAPABILITIES = frozenset({
    "none", "agent.plan", "mem.read", "fs.read", "db.read",
    "sched.read",
})
# Backwards-compatible name; the set is the narrowed read set.
SAFE_CAPABILITIES = READ_CAPABILITIES

#: Live tools that may execute without an author opt-in: the two
#: capability-less public catalog reads (registry allowlist).
EXECUTION_ALLOWLIST = frozenset({"help", "tools_list"})
SELF_NAMES = frozenset({"verify_fabric", "verification_fabric"})

KNOWN_TYPES = frozenset({
    "string", "integer", "number", "boolean", "array", "object",
    "null", "any",
})
PROOF_LEVELS = ("fixture", "live", "unknown")
GRAPH_DIMENSIONS = (
    "inputs", "outputs", "cost", "latency", "idempotency",
    "surfaces",
)
ANNOTATION_KEYS = frozenset({
    "read_only", "destructive", "idempotent", "open_world",
})
RESULT_PROTOCOLS = frozenset({"", "dict_ok", "raw"})

# Effects bitmask (nomorals.agents.craftanything.effects layout).
_EFFECT_IDEMPOTENT = 1 << 9
_EFFECT_CARRIES_CONTENT = 1 << 10
_EFFECT_KNOWN_MASK = (1 << 13) - 1
_EFFECT_ALLOWED = _EFFECT_IDEMPOTENT | _EFFECT_CARRIES_CONTENT

#: Capability vocabulary snapshot, used only when the policy module
#: cannot be imported (standalone fixture use). In-tree, the live
#: Capability.ALL is authoritative.
_FALLBACK_CAPABILITIES = frozenset({
    "fs.read", "fs.write", "fs.delete", "exec.shell", "exec.code",
    "exec.install", "net.out", "net.download", "net.browser",
    "model.call", "model.download", "train.run", "train.gpu",
    "mem.read", "mem.write", "db.read", "db.write", "db.admin",
    "agent.spawn", "agent.plan", "agent.subagents",
    "mission.start", "social.post", "social.read", "social.dm",
    "social.bulk", "social.play", "sys.config", "sys.backup",
    "sys.shutdown", "sched.read", "sched.write", "media.gen",
    "research.advanced", "anime.lookup", "builders.proxy",
    "characters.manage", "community.miniapp", "community.fun",
    "finance", "location.manage", "publicface.manage",
    "pulses.manage", "shopping.deals", "shows.manage",
    "stream.read", "training.export", "travel.manage",
    "travel.whitelabel", "verify.run", "none",
})

_SCHEMA_KEYWORDS = frozenset({
    "type", "enum", "const", "default", "description", "title",
    "examples", "deprecated", "readOnly", "writeOnly",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "multipleOf", "minLength", "maxLength", "pattern", "format",
    "items", "prefixItems", "minItems", "maxItems", "uniqueItems",
    "properties", "required", "additionalProperties", "minProperties",
    "maxProperties", "anyOf", "oneOf", "allOf",
})
_SUPPORTED_FORMATS = frozenset({
    "email", "date", "date-time", "uuid", "uri", "url",
    "hostname", "ipv4",
})
_GRACEFUL_ERROR_KINDS = frozenset({
    "bad_input", "validation", "validation.failed", "invalid",
    "invalid_argument", "invalid_arguments", "parse.error",
    "not_found", "tool.not_found", "storage.not_found",
    "unsupported", "unsupported_operation", "unknown_tool",
    "unknown_action", "missing_argument", "out_of_bounds",
})
_NON_GRACEFUL_PREFIXES = (
    "policy.", "auth.", "budget.", "storage.", "network.",
    "unhandled.", "tool.timeout", "task.", "model.", "quota.",
    "payment.", "dependency.", "config.",
)


def _known_capabilities(extra: Any = None) -> frozenset:
    try:
        from ..core.policy import Capability
        known = set(Capability.ALL) | {"none"}
    except Exception:  # noqa: BLE001 - standalone fixture fallback
        known = set(_FALLBACK_CAPABILITIES)
    if extra:
        known.update(str(c) for c in extra)
    return frozenset(known)


def _err(message: str, kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind,
            "organ": "verification_fabric"}


# ------------------------------------------------------------------
# Type-faithful, bounded canonical encoding
# ------------------------------------------------------------------

class _TooLarge(Exception):
    pass


def _encode(value: Any, out: list[str], budget: list[int],
            depth: int, seen: set[int]) -> None:
    if depth > 32:
        raise ValueError("value nested deeper than 32 levels")

    def emit(text: str) -> None:
        budget[0] -= len(text.encode("utf-8"))
        if budget[0] < 0:
            raise _TooLarge
        out.append(text)

    if value is None:
        emit('{"t":"null"}')
    elif isinstance(value, bool):
        emit('{"t":"bool","v":true}' if value
             else '{"t":"bool","v":false}')
    elif isinstance(value, int):
        emit(json.dumps({"t": "int", "v": str(value)}))
    elif isinstance(value, float):
        if math.isnan(value):
            token = "nan"
        elif math.isinf(value):
            token = "inf" if value > 0 else "-inf"
        else:
            token = repr(value)
        emit(json.dumps({"t": "float", "v": token}))
    elif isinstance(value, Decimal):
        emit(json.dumps({"t": "decimal", "v": str(value)}))
    elif isinstance(value, str):
        emit(json.dumps({"t": "str", "v": value},
                        ensure_ascii=False))
    elif isinstance(value, (bytes, bytearray)):
        emit(json.dumps({
            "t": "bytes",
            "v": base64.b64encode(bytes(value)).decode("ascii"),
        }))
    elif isinstance(value, (list, tuple)):
        if id(value) in seen:
            raise ValueError("cyclic value cannot be canonicalized")
        seen.add(id(value))
        emit('{"t":"%s","v":['
             % ("list" if isinstance(value, list) else "tuple"))
        for index, item in enumerate(value):
            if index:
                emit(",")
            _encode(item, out, budget, depth + 1, seen)
        emit("]}")
        seen.discard(id(value))
    elif isinstance(value, (set, frozenset)):
        parts = sorted(_canonical(item) for item in value)
        emit('{"t":"set","v":[' + ",".join(parts) + "]}")
    elif isinstance(value, dict):
        if id(value) in seen:
            raise ValueError("cyclic value cannot be canonicalized")
        seen.add(id(value))
        entries = sorted(
            (_canonical(key), item) for key, item in value.items())
        emit('{"t":"dict","v":[')
        for index, (key_text, item) in enumerate(entries):
            if index:
                emit(",")
            emit("[" + key_text + ",")
            _encode(item, out, budget, depth + 1, seen)
            emit("]")
        emit("]}")
        seen.discard(id(value))
    elif isinstance(value, datetime):
        emit(json.dumps({"t": "datetime", "v": value.isoformat()}))
    else:
        raise ValueError(
            f"value of type {type(value).__name__} is not "
            "canonicalizable")


def _canonical(value: Any, limit: int = MAX_RESULT_BYTES) -> str:
    """Type-faithful canonical form; raises _TooLarge past limit.

    Distinct values never collide across types: b"x" vs "b'x'",
    {1: "a"} vs {"1": "a"}, 1 vs 1.0 vs True all encode apart.
    Encoding aborts as soon as the byte budget is spent, so an
    oversized result is never fully copied to measure it.
    """
    out: list[str] = []
    _encode(value, out, [limit], 0, set())
    return "".join(out)


def _sha(value: Any) -> str:
    return hashlib.sha256(
        _canonical(value, limit=4 * MAX_RESULT_BYTES)
        .encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bounded_int(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    if not low <= value <= high:
        raise ValueError(
            f"{name} must be {low}..{high}, got {value}; "
            "refused, never clamped")
    return value


def _validate_bounds(count: Any, deadline_s: Any,
                     total_budget_s: Any) -> tuple[int, int, int]:
    count = _bounded_int(count, "count", 1, MAX_CASES)
    deadline_s = _bounded_int(deadline_s, "deadline_s", 1,
                              MAX_DEADLINE_S)
    total_budget_s = _bounded_int(
        total_budget_s, "total_budget_s", 1, MAX_TOTAL_BUDGET_S)
    return count, deadline_s, total_budget_s


# ------------------------------------------------------------------
# Spec normalization: live ToolSpec (flat parameter map), JSON-schema
# dict, or fixture dict. Both parameter shapes, per-property
# required, type "any", resolved annotations, and every field the
# safety gate reads. Malformed shapes are preserved as flags for
# contract_check / safety_class, never crashed on or dropped.
# ------------------------------------------------------------------

_TYPE_WORDS = {
    "str": "string", "string": "string", "int": "integer",
    "integer": "integer", "bool": "boolean", "boolean": "boolean",
    "float": "number", "number": "number", "list": "array",
    "array": "array", "dict": "object", "object": "object",
    "bytes": "string", "any": "any",
}


def _parse_string_schema(text: str) -> dict[str, Any]:
    match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\b(.*)$",
                     text.strip(), re.S)
    if not match or match.group(1).lower() not in _TYPE_WORDS:
        return {"type": "any", "description": text} if text \
            else {"type": "any"}
    entry: dict[str, Any] = {
        "type": _TYPE_WORDS[match.group(1).lower()]}
    rest = match.group(2).strip().lstrip("—-:| ").strip()
    if rest:
        entry["description"] = rest
    return entry


def normalize_spec(spec: Any) -> dict[str, Any]:
    if isinstance(spec, dict) and spec.get("_normalized"):
        return spec
    malformed: list[str] = []
    if isinstance(spec, dict):
        raw = dict(spec)
        resolved = None
    else:
        raw = {key: getattr(spec, key, None) for key in (
            "name", "description", "capability",
            "action_capabilities", "parameters", "confirm", "kind",
            "metadata", "annotations", "needs_brain", "fn",
            "output_schema", "result_protocol", "effects",
            "deprecated", "version", "replaced_by", "lease_needs",
            "cancellation", "handler", "func", "title")}
        resolved = None
        resolver = getattr(spec, "resolved_annotations", None)
        if callable(resolver):
            try:
                resolved = resolver()
            except Exception:  # noqa: BLE001 - named, not hidden
                malformed.append("resolved_annotations() raised")
    params = raw.get("parameters")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        malformed.append(
            f"parameters is {type(params).__name__}, not an object")
        params = {}
    props: dict[str, Any] = {}
    required: list[str] = []
    json_schema_shape = (
        params.get("type") == "object"
        and isinstance(params.get("properties"), dict)
        and set(params) <= {
            "type", "properties", "required",
            "additionalProperties", "description", "$schema",
            "title"})
    if json_schema_shape:
        props = dict(params["properties"])
        raw_required = params.get("required") or []
        if isinstance(raw_required, (list, tuple)):
            required = [str(r) for r in raw_required]
        else:
            malformed.append("parameters.required is not a list")
    else:
        # Live flat map: {name: {type, required: true, default}}.
        for name, entry in params.items():
            if name in ("type", "required", "additionalProperties") \
                    and not isinstance(entry, (dict, str)):
                continue
            props[str(name)] = entry
    clean_props: dict[str, Any] = {}
    for name, entry in props.items():
        if isinstance(entry, str):
            entry = _parse_string_schema(entry)
        if isinstance(entry, dict):
            entry = dict(entry)
            # Flat-map marker is a bool; a list is a nested
            # object schema's own required declaration.
            if isinstance(entry.get("required"), bool):
                if entry.pop("required") is True \
                        and name not in required:
                    required.append(name)
            ptype = entry.get("type")
            if isinstance(ptype, str) and ptype in _TYPE_WORDS:
                entry["type"] = _TYPE_WORDS[ptype]
        clean_props[name] = entry
    annotations = raw.get("annotations")
    if annotations is None:
        annotations = {}
    if not isinstance(annotations, dict):
        malformed.append(
            f"annotations is {type(annotations).__name__}, "
            "not an object")
        annotations = {}
    if resolved is None:
        resolved = raw.get("resolved_annotations")
    if not isinstance(resolved, dict):
        resolved = dict(annotations)
    metadata = raw.get("metadata")
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        malformed.append(
            f"metadata is {type(metadata).__name__}, not an object")
        metadata = {"_malformed_metadata": True}
    action_caps = raw.get("action_capabilities") or {}
    if not isinstance(action_caps, dict):
        malformed.append("action_capabilities is not an object")
        action_caps = {}
    output_schema = raw.get("output_schema") or {}
    if not isinstance(output_schema, dict):
        malformed.append("output_schema is not an object")
        output_schema = {}
    return {
        "_normalized": True,
        "name": str(raw.get("name") or ""),
        "description": str(raw.get("description") or ""),
        "capability": str(raw.get("capability") or "").strip(),
        "action_capabilities": {
            str(k).strip().lower(): str(v).strip()
            for k, v in action_caps.items()},
        "properties": clean_props,
        "required": sorted(required),
        "confirm": raw.get("confirm", False),
        "kind": str(raw.get("kind") or "io"),
        "annotations": dict(annotations),
        "resolved_annotations": dict(resolved),
        "metadata": metadata,
        "needs_brain": raw.get("needs_brain"),
        "output_schema": output_schema,
        "result_protocol": str(raw.get("result_protocol") or ""),
        "effects": raw.get("effects"),
        "deprecated": bool(raw.get("deprecated")),
        "version": str(raw.get("version") or ""),
        "replaced_by": str(raw.get("replaced_by") or ""),
        "lease_needs": raw.get("lease_needs"),
        "cancellation": str(raw.get("cancellation") or ""),
        "malformed": malformed,
        "title": str(raw.get("title") or ""),
        # ToolSpec.fn is canonical; handler/func/callable are
        # resolution aliases for live-like registries.
        "fn": (raw.get("fn") if callable(raw.get("fn")) else
               next((raw[a] for a in ("handler", "func",
                                      "callable")
                     if callable(raw.get(a))), raw.get("fn"))),
    }


def _graph_findings(metadata: dict[str, Any]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []

    def flag(code: str, detail: str) -> None:
        findings.append({"code": code, "detail": detail})

    if metadata.get("_malformed_metadata"):
        flag("metadata_not_object", "metadata is not an object")
        return findings
    graph = metadata.get("graph")
    if graph is None:
        return findings
    if not isinstance(graph, dict):
        flag("graph_not_object",
             f"metadata.graph is {type(graph).__name__}, "
             "not an object")
        return findings
    for dimension, value in sorted(graph.items()):
        if dimension not in GRAPH_DIMENSIONS:
            flag("graph_unknown_dimension",
                 f"metadata.graph declares unknown dimension "
                 f"{dimension!r}")
            continue
        if dimension == "idempotency" and isinstance(value, bool):
            continue
        values = (value,) if isinstance(value, str) else value
        if not isinstance(values, (list, tuple)) or not values:
            flag("graph_value_malformed",
                 f"metadata.graph[{dimension!r}] must be a "
                 "non-blank string or list of strings")
            continue
        for item in values:
            if dimension == "idempotency" \
                    and isinstance(item, bool):
                continue
            if not isinstance(item, str) or not item.strip():
                flag("graph_value_malformed",
                     f"metadata.graph[{dimension!r}] values must "
                     f"be non-blank strings, got {item!r}")
            elif dimension == "idempotency" \
                    and item.strip().lower() not in ("true", "false"):
                flag("graph_value_malformed",
                     "metadata.graph['idempotency'] must declare "
                     "'true' or 'false'")
        if dimension == "idempotency" and len(values) != 1:
            flag("graph_value_malformed",
                 "metadata.graph['idempotency'] must declare "
                 "exactly one value")
    return findings


def _declared_idempotent(s: dict[str, Any]) -> bool | None:
    graph = s["metadata"].get("graph")
    if isinstance(graph, dict) and "idempotency" in graph:
        value = graph["idempotency"]
        if isinstance(value, bool):
            return value
        if isinstance(value, (list, tuple)) and len(value) == 1:
            value = value[0]
        if isinstance(value, str):
            if value.strip().lower() == "true":
                return True
            if value.strip().lower() == "false":
                return False
    annotation = s["annotations"].get("idempotent")
    if isinstance(annotation, bool):
        return annotation
    return None


def _opted_in(s: dict[str, Any]) -> bool:
    verification = s["metadata"].get("verification")
    return isinstance(verification, dict) \
        and verification.get("execute") is True


def safety_class(spec: Any, *,
                 guarded: bool = False) -> dict[str, Any]:
    """Execution is earned, never assumed. Every blocker is named.

    ``safe_to_execute`` is the classification gate (fixture and
    live alike). ``live_execution_allowed`` additionally requires
    the allowlist or an author opt-in, because declarations alone
    do not make repeated generated/fuzzed execution safe.
    ``guarded`` records that the caller also vetoes per-case
    capability rungs; it never bypasses a blocker — a declared
    non-read action rung blocks the tool outright on this fabric,
    guard or no guard.
    """
    s = normalize_spec(spec)
    blockers: list[str] = []
    if s["name"] in SELF_NAMES:
        blockers.append(
            "verify_fabric never executes itself (recursion)")
    if s["malformed"]:
        blockers.append("malformed spec: " + "; ".join(s["malformed"]))
    graph_bad = _graph_findings(s["metadata"])
    if graph_bad:
        blockers.append(
            "malformed graph declaration: "
            + "; ".join(f["code"] for f in graph_bad))
    resolved = s["resolved_annotations"]
    if resolved.get("read_only") is not True:
        blockers.append("read_only annotation is not declared True")
    if s["annotations"].get("read_only") is True \
            and s["annotations"].get("destructive") is True:
        blockers.append(
            "annotations contradict: read_only and destructive")
    if resolved.get("destructive") is True:
        blockers.append("declared destructive")
    if s["capability"] not in READ_CAPABILITIES:
        blockers.append(
            f"capability {s['capability']!r} is not a local "
            "read rung")
    for action, cap in sorted(s["action_capabilities"].items()):
        if cap not in READ_CAPABILITIES:
            blockers.append(
                f"action {action!r} rung {cap!r} is not a local "
                "read rung")
    if s["confirm"]:
        blockers.append("tool requires confirmation")
    if s["needs_brain"] is not False:
        blockers.append(
            "needs_brain is not declared False "
            f"(got {s['needs_brain']!r}); brain tools are "
            "never executed by the fabric")
    if s["deprecated"]:
        blockers.append(
            "tool is deprecated"
            + (f" (replaced_by {s['replaced_by']!r})"
               if s["replaced_by"] else ""))
    effects = s["effects"]
    if effects is not None:
        if not isinstance(effects, int) \
                or isinstance(effects, bool) or effects < 0:
            blockers.append(f"effects {effects!r} is not a bitmask")
        elif effects & ~_EFFECT_KNOWN_MASK:
            blockers.append(
                f"effects {effects:#x} declares unknown bits")
        elif effects & ~_EFFECT_ALLOWED:
            blockers.append(
                f"effects {effects:#x} declares mutating or "
                "network effects beyond idempotent/content")
    live_blockers = list(blockers)
    if s["name"] not in EXECUTION_ALLOWLIST and not _opted_in(s):
        live_blockers.append(
            "live execution requires an allowlist entry or author "
            "opt-in metadata['verification']['execute']=True; "
            "declarations alone do not earn repeated execution")
    return {
        "safe_to_execute": not blockers,
        "blockers": blockers,
        "live_execution_allowed": not live_blockers,
        "live_blockers": live_blockers,
        "strong_action_rungs": sorted({
            cap for cap in s["action_capabilities"].values()
            if cap not in READ_CAPABILITIES}),
        "guarded": guarded,
    }


# ------------------------------------------------------------------
# Schema validation (the subset the generator honours). Unsupported
# keywords are named, never silently ignored.
# ------------------------------------------------------------------

def _schema_problems(schema: Any, path: str = "$") -> list[str]:
    """Static problems with a schema itself (unsupported/invalid)."""
    problems: list[str] = []
    if isinstance(schema, bool):
        return problems
    if not isinstance(schema, dict):
        return [f"{path}: schema is not an object"]
    for keyword in sorted(set(schema) - _SCHEMA_KEYWORDS):
        problems.append(
            f"{path}: unsupported schema keyword {keyword!r}")
    ptype = schema.get("type")
    types = ptype if isinstance(ptype, list) else [ptype]
    for item in types:
        if item is not None and item not in KNOWN_TYPES:
            problems.append(f"{path}: unknown type {item!r}")
    fmt = schema.get("format")
    if fmt is not None and fmt not in _SUPPORTED_FORMATS:
        problems.append(f"{path}: unsupported format {fmt!r}")
    pattern = schema.get("pattern")
    if pattern is not None:
        try:
            re.compile(str(pattern))
        except re.error:
            problems.append(f"{path}: pattern does not compile")
    lo, hi = schema.get("minimum"), schema.get("maximum")
    if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) \
            and lo > hi:
        problems.append(f"{path}: minimum {lo} > maximum {hi}")
    min_len, max_len = schema.get("minLength"), schema.get("maxLength")
    if isinstance(min_len, int) and isinstance(max_len, int) \
            and min_len > max_len:
        problems.append(
            f"{path}: minLength {min_len} > maxLength {max_len}")
    for key in ("minLength", "maxLength", "minItems", "maxItems",
                "minProperties", "maxProperties"):
        value = schema.get(key)
        if value is not None and (not isinstance(value, int)
                                  or isinstance(value, bool)
                                  or value < 0):
            problems.append(f"{path}: {key} {value!r} is invalid")
    min_items, max_items = schema.get("minItems"), \
        schema.get("maxItems")
    if isinstance(min_items, int) and isinstance(max_items, int) \
            and min_items > max_items:
        problems.append(
            f"{path}: minItems {min_items} > maxItems {max_items}")
    enum = schema.get("enum")
    if enum is not None and (not isinstance(enum, list) or not enum):
        problems.append(f"{path}: enum must be non-empty")
    props = schema.get("properties")
    if isinstance(props, dict):
        for name, sub in sorted(props.items()):
            problems.extend(_schema_problems(sub, f"{path}.{name}"))
    if isinstance(schema.get("items"), dict):
        problems.extend(_schema_problems(schema["items"],
                                         f"{path}[]"))
    for branch in ("anyOf", "oneOf", "allOf"):
        options = schema.get(branch)
        if options is not None:
            if not isinstance(options, list) or not options:
                problems.append(f"{path}: {branch} must be non-empty")
            else:
                for index, sub in enumerate(options):
                    problems.extend(_schema_problems(
                        sub, f"{path}.{branch}[{index}]"))
    return problems


def _type_ok(value: Any, ptype: str) -> bool:
    return {
        "any": True,
        "string": isinstance(value, str),
        "integer": isinstance(value, int)
        and not isinstance(value, bool),
        "number": isinstance(value, (int, float))
        and not isinstance(value, bool)
        and not (isinstance(value, float)
                 and (math.isnan(value) or math.isinf(value))),
        "boolean": isinstance(value, bool),
        "array": isinstance(value, list),
        "object": isinstance(value, dict),
        "null": value is None,
    }.get(ptype, False)


def _validate_value(value: Any, schema: Any,
                    path: str = "$") -> list[str]:
    """Validate a value against the supported schema subset."""
    problems: list[str] = []
    if schema is True or schema == {}:
        return problems
    if schema is False:
        return [f"{path}: value not allowed"]
    if not isinstance(schema, dict):
        return [f"{path}: schema is not an object"]
    if "const" in schema and value != schema["const"]:
        problems.append(f"{path}: does not equal const")
    enum = schema.get("enum")
    if isinstance(enum, list) and enum and value not in enum:
        problems.append(f"{path}: not in enum")
    for branch in ("anyOf", "oneOf"):
        options = schema.get(branch)
        if isinstance(options, list) and options:
            matches = sum(
                1 for option in options
                if not _validate_value(value, option, path))
            if branch == "anyOf" and matches == 0:
                problems.append(f"{path}: matches no anyOf branch")
            if branch == "oneOf" and matches != 1:
                problems.append(
                    f"{path}: matches {matches} oneOf branches")
    all_of = schema.get("allOf")
    if isinstance(all_of, list):
        for option in all_of:
            problems.extend(_validate_value(value, option, path))
    ptype = schema.get("type")
    types = ptype if isinstance(ptype, list) else \
        [ptype] if ptype else []
    if types and not any(_type_ok(value, str(t)) for t in types):
        problems.append(
            f"{path}: type {type(value).__name__} not in {types}")
        return problems
    if isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        lo, hi = schema.get("minimum"), schema.get("maximum")
        if isinstance(lo, (int, float)) and value < lo:
            problems.append(f"{path}: {value} < minimum {lo}")
        if isinstance(hi, (int, float)) and value > hi:
            problems.append(f"{path}: {value} > maximum {hi}")
        excl_lo = schema.get("exclusiveMinimum")
        if isinstance(excl_lo, (int, float)) \
                and not isinstance(excl_lo, bool) and value <= excl_lo:
            problems.append(
                f"{path}: {value} <= exclusiveMinimum {excl_lo}")
        elif excl_lo is True and isinstance(lo, (int, float)) \
                and value <= lo:
            problems.append(f"{path}: {value} <= minimum {lo} "
                            "(exclusive)")
        excl_hi = schema.get("exclusiveMaximum")
        if isinstance(excl_hi, (int, float)) \
                and not isinstance(excl_hi, bool) and value >= excl_hi:
            problems.append(
                f"{path}: {value} >= exclusiveMaximum {excl_hi}")
        elif excl_hi is True and isinstance(hi, (int, float)) \
                and value >= hi:
            problems.append(f"{path}: {value} >= maximum {hi} "
                            "(exclusive)")
        multiple = schema.get("multipleOf")
        if isinstance(multiple, (int, float)) and multiple:
            quotient = value / multiple
            if abs(quotient - round(quotient)) > 1e-9:
                problems.append(
                    f"{path}: {value} not multipleOf {multiple}")
    if isinstance(value, str):
        min_len, max_len = schema.get("minLength"), \
            schema.get("maxLength")
        if isinstance(min_len, int) and len(value) < min_len:
            problems.append(
                f"{path}: length {len(value)} < minLength {min_len}")
        if isinstance(max_len, int) and len(value) > max_len:
            problems.append(
                f"{path}: length {len(value)} > maxLength {max_len}")
        pattern = schema.get("pattern")
        if pattern is not None:
            try:
                if not re.search(str(pattern), value):
                    problems.append(f"{path}: does not match pattern")
            except re.error:
                problems.append(f"{path}: pattern does not compile")
    if isinstance(value, list):
        min_items, max_items = schema.get("minItems"), \
            schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            problems.append(
                f"{path}: {len(value)} items < minItems {min_items}")
        if isinstance(max_items, int) and len(value) > max_items:
            problems.append(
                f"{path}: {len(value)} items > maxItems {max_items}")
        if schema.get("uniqueItems"):
            encoded = [_canonical(item) for item in value]
            if len(set(encoded)) != len(encoded):
                problems.append(f"{path}: items are not unique")
        prefix = schema.get("prefixItems")
        if isinstance(prefix, list):
            for index, sub in enumerate(prefix):
                if index < len(value):
                    problems.extend(_validate_value(
                        value[index], sub, f"{path}[{index}]"))
        items = schema.get("items")
        if isinstance(items, dict):
            start = len(prefix) if isinstance(prefix, list) else 0
            for index in range(start, len(value)):
                problems.extend(_validate_value(
                    value[index], items, f"{path}[{index}]"))
    if isinstance(value, dict):
        for req in schema.get("required") or []:
            if req not in value:
                problems.append(f"{path}: missing required {req!r}")
        props = schema.get("properties") or {}
        if isinstance(props, dict):
            for name, sub in props.items():
                if name in value:
                    problems.extend(_validate_value(
                        value[name], sub, f"{path}.{name}"))
            if schema.get("additionalProperties") is False:
                for name in sorted(set(value) - set(props)):
                    problems.append(
                        f"{path}: additional property {name!r}")
        min_props = schema.get("minProperties")
        max_props = schema.get("maxProperties")
        if isinstance(min_props, int) and len(value) < min_props:
            problems.append(f"{path}: too few properties")
        if isinstance(max_props, int) and len(value) > max_props:
            problems.append(f"{path}: too many properties")
    return problems


def _input_schema(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": s["properties"],
        "required": list(s["required"]),
        "additionalProperties": False,
    }


# ------------------------------------------------------------------
# Contract checks (static; no execution, proof stays unknown)
# ------------------------------------------------------------------

def contract_check(spec: Any,
                   known_capabilities: Any = None) -> dict[str, Any]:
    s = normalize_spec(spec)
    findings: list[dict[str, str]] = []

    def flag(code: str, detail: str) -> None:
        findings.append({"code": code, "detail": detail})

    known = _known_capabilities(known_capabilities)
    for problem in s["malformed"]:
        flag("malformed_spec", problem)
    if not s["name"]:
        flag("unnamed_tool", "spec has no name")
    if not s["capability"]:
        flag("missing_capability", "no capability declared")
    elif s["capability"] not in known:
        flag("unknown_capability",
             f"capability {s['capability']!r} is not in the "
             "capability vocabulary")
    for action, cap in sorted(s["action_capabilities"].items()):
        if not cap:
            flag("missing_capability",
                 f"action {action!r} declares no capability")
        elif cap not in known:
            flag("unknown_capability",
                 f"action {action!r} capability {cap!r} is not "
                 "in the capability vocabulary")
    if not s["description"].strip():
        flag("missing_description", "no description declared")
    if s["result_protocol"] not in RESULT_PROTOCOLS:
        flag("unknown_result_protocol",
             f"result_protocol {s['result_protocol']!r} unknown")
    if s["confirm"] not in (False, True, "biometric"):
        flag("malformed_confirm",
             f"confirm {s['confirm']!r} is not False/True/"
             "'biometric'")
    if s["deprecated"]:
        flag("deprecated_tool",
             "tool is deprecated"
             + (f" (replaced_by {s['replaced_by']!r})"
                if s["replaced_by"] else ""))
    effects = s["effects"]
    if effects is not None:
        if not isinstance(effects, int) \
                or isinstance(effects, bool) or effects < 0:
            flag("malformed_effects",
                 f"effects {effects!r} is not a bitmask")
        elif effects & ~_EFFECT_KNOWN_MASK:
            flag("unknown_effects_bits",
                 f"effects {effects:#x} declares unknown bits")
    annotations = s["annotations"]
    for key, value in sorted(annotations.items()):
        if key not in ANNOTATION_KEYS:
            flag("unknown_annotation",
                 f"annotation {key!r} is not a known annotation")
        elif not isinstance(value, bool):
            flag("malformed_annotation",
                 f"annotation {key!r} is {value!r}, not a bool")
    if annotations.get("read_only") is True \
            and annotations.get("destructive") is True:
        flag("annotation_contradiction",
             "read_only and destructive are both True")
    findings.extend(_graph_findings(s["metadata"]))
    for req in s["required"]:
        if req not in s["properties"]:
            flag("required_undeclared",
                 f"required parameter {req!r} has no schema")
    for pname, schema in sorted(s["properties"].items()):
        if not isinstance(schema, dict):
            flag("schema_not_object", f"{pname}: schema is not a dict")
            continue
        for problem in _schema_problems(schema, pname):
            code = "unknown_type" if "unknown type" in problem \
                else "unsupported_schema" \
                if "unsupported" in problem else "invalid_schema"
            flag(code, problem)
    if s["output_schema"]:
        for problem in _schema_problems(s["output_schema"],
                                        "output_schema"):
            code = "unsupported_output_schema" \
                if "unsupported" in problem else "invalid_schema"
            flag(code, problem)
    fn = s["fn"]
    if callable(fn):
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            sig = None
        if sig is not None:
            params = sig.parameters
            variadic = any(
                p.kind is inspect.Parameter.VAR_KEYWORD
                for p in params.values())
            if not variadic:
                for pname in s["properties"]:
                    if pname not in params:
                        flag("declared_not_accepted",
                             f"schema declares {pname!r} but the "
                             "handler does not accept it")
                for pname, param in params.items():
                    if param.default is inspect.Parameter.empty \
                            and param.kind in (
                                inspect.Parameter.POSITIONAL_ONLY,
                                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                                inspect.Parameter.KEYWORD_ONLY) \
                            and pname not in s["required"]:
                        flag("accepted_required_undeclared",
                             f"handler requires {pname!r} but the "
                             "schema does not list it required")
    graph = s["metadata"].get("graph")
    declared_dims = sorted(
        dim for dim in graph if dim in GRAPH_DIMENSIONS) \
        if isinstance(graph, dict) else []
    return {
        "ok": True, "tool": s["name"],
        "contract_clean": not findings, "findings": findings,
        "capability": s["capability"],
        "action_capabilities": dict(s["action_capabilities"]),
        "parameters": sorted(s["properties"]),
        "required": s["required"],
        "graph_declared_dimensions": declared_dims,
        "safety": safety_class(s),
        "proof_level": "unknown",
        "proof_note": "contract check is static; execution proof "
                      "requires run/fuzz on an allowlisted or "
                      "opted-in safe tool",
    }


# ------------------------------------------------------------------
# Deterministic case generation honouring declared constraints.
# Unsupported constraints refuse by name; generated cases are
# validated against the input schema before they are returned.
# ------------------------------------------------------------------

class _UnsupportedSchema(Exception):
    pass


def _pattern_value(pattern: str, rng: random.Random,
                   min_length: int = 0) -> str:
    """Generate a string for a simple anchored pattern subset."""
    text = pattern
    if text.startswith("^"):
        text = text[1:]
    if text.endswith("$") and not text.endswith("\\$"):
        text = text[:-1]
    out: list[str] = []
    index = 0

    def atom() -> str:
        nonlocal index
        if index >= len(text):
            raise _UnsupportedSchema(
                f"pattern {pattern!r} ends mid-atom")
        char = text[index]
        if char == "(":
            depth, start = 1, index + 1
            index += 1
            while index < len(text) and depth:
                if text[index] == "(":
                    depth += 1
                elif text[index] == ")":
                    depth -= 1
                index += 1
            if depth:
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} has unbalanced group")
            inner = text[start:index - 1]
            if inner.startswith("?:"):
                inner = inner[2:]
            elif inner.startswith("?"):
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} uses a group construct "
                    "the generator does not honour")
            choices = inner.split("|")
            return _pattern_value(
                "^" + rng.choice(choices) + "$", rng, min_length)
        if char == "[":
            end = text.find("]", index)
            if end < 0:
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} has unbalanced class")
            body = text[index + 1:end]
            index = end + 1
            if body.startswith("^"):
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} uses a negated class "
                    "the generator does not honour")
            chars: list[str] = []
            pos = 0
            while pos < len(body):
                if body[pos] == "\\" and pos + 1 < len(body):
                    esc = body[pos + 1]
                    chars.extend({"d": "0123456789",
                                  "w": "abcXYZ_09",
                                  "s": " "}.get(esc, esc))
                    pos += 2
                elif pos + 2 < len(body) and body[pos + 1] == "-":
                    lo, hi = ord(body[pos]), ord(body[pos + 2])
                    if hi - lo > 64:
                        raise _UnsupportedSchema(
                            f"pattern {pattern!r} class range "
                            "too wide")
                    chars.extend(chr(c) for c in range(lo, hi + 1))
                    pos += 3
                else:
                    chars.append(body[pos])
                    pos += 1
            if not chars:
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} has an empty class")
            return rng.choice(chars)
        if char == "\\":
            if index + 1 >= len(text):
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} ends with an escape")
            esc = text[index + 1]
            index += 2
            return rng.choice({"d": "0123456789",
                               "w": "abcXYZ_09",
                               "s": " "}.get(esc, esc))
        if char in ".|*+?{}":
            raise _UnsupportedSchema(
                f"pattern {pattern!r} uses {char!r} the "
                "generator does not honour")
        index += 1
        return char

    while index < len(text):
        piece = atom()
        repeat = 1
        if index < len(text) and text[index] in "*+?":
            quantifier = text[index]
            index += 1
            wide = max(3, min_length)
            repeat = {"*": rng.randint(0, wide),
                      "+": rng.randint(1, wide),
                      "?": rng.randint(0, 1)}[quantifier]
        elif index < len(text) and text[index] == "{":
            end = text.find("}", index)
            if end < 0:
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} has unbalanced braces")
            body = text[index + 1:end]
            index = end + 1
            match = re.fullmatch(r"(\d+)(?:,(\d*))?", body)
            if not match:
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} quantifier {body!r} "
                    "not honoured")
            low = int(match.group(1))
            high = int(match.group(2)) if match.group(2) \
                else low if "," not in body else low + 3
            if high < low or high > 512:
                raise _UnsupportedSchema(
                    f"pattern {pattern!r} quantifier out of range")
            repeat = rng.randint(low, high)
        if index < len(text) and text[index] == "?":
            index += 1  # lazy marker; count already chosen
        out.append(piece * repeat)
    value = "".join(out)
    if not re.search(pattern, value):
        raise _UnsupportedSchema(
            f"pattern {pattern!r} could not be generated")
    return value


def _format_value(fmt: str, rng: random.Random) -> str:
    return {
        "email": f"verify{rng.randint(1, 9999)}@example.com",
        "date": "2026-01-15",
        "date-time": "2026-01-15T12:00:00Z",
        "uuid": "123e4567-e89b-12d3-a456-426614174000",
        "uri": "https://example.com/verify",
        "url": "https://example.com/verify",
        "hostname": "example.com",
        "ipv4": "192.0.2.1",
    }[fmt]


def _numeric_bounds(schema: dict[str, Any]) -> tuple[float, float]:
    lo = schema.get("minimum", 0)
    hi = schema.get("maximum", 100)
    if not isinstance(lo, (int, float)) or isinstance(lo, bool):
        lo = 0
    if not isinstance(hi, (int, float)) or isinstance(hi, bool):
        hi = lo + 100
    excl_lo = schema.get("exclusiveMinimum")
    if isinstance(excl_lo, (int, float)) \
            and not isinstance(excl_lo, bool):
        lo = max(lo, excl_lo)
    excl_hi = schema.get("exclusiveMaximum")
    if isinstance(excl_hi, (int, float)) \
            and not isinstance(excl_hi, bool):
        hi = min(hi, excl_hi)
    if hi < lo:
        raise _UnsupportedSchema(
            f"numeric bounds {lo}..{hi} are empty")
    return float(lo), float(hi)


def _gen_value(schema: dict[str, Any], rng: random.Random,
               depth: int = 0) -> Any:
    if depth > 6:
        raise _UnsupportedSchema("schema nested deeper than 6")
    if not isinstance(schema, dict):
        raise _UnsupportedSchema("schema is not an object")
    problems = _schema_problems(schema)
    if problems:
        raise _UnsupportedSchema("; ".join(problems))
    if "const" in schema:
        return copy.deepcopy(schema["const"])
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return copy.deepcopy(rng.choice(enum))
    if "default" in schema and rng.random() < 0.5 \
            and not _validate_value(schema["default"], schema):
        # A declared default is a known-good value from the live
        # contract; half the cases exercise it, half explore.
        # An invalid default is never generated.
        return copy.deepcopy(schema["default"])
    for branch in ("anyOf", "oneOf"):
        options = schema.get(branch)
        if isinstance(options, list) and options:
            errors = []
            for option in rng.sample(options, len(options)):
                try:
                    value = _gen_value(option, rng, depth + 1)
                except _UnsupportedSchema as exc:
                    errors.append(str(exc))
                    continue
                if not _validate_value(value, schema):
                    return value
            raise _UnsupportedSchema(
                f"{branch} branches could not be generated: "
                + "; ".join(errors))
    all_of = schema.get("allOf")
    if isinstance(all_of, list) and all_of:
        merged: dict[str, Any] = {
            k: v for k, v in schema.items() if k != "allOf"}
        for option in all_of:
            if not isinstance(option, dict):
                raise _UnsupportedSchema("allOf branch not object")
            for key, value in option.items():
                if key == "properties" and isinstance(value, dict):
                    props = dict(merged.get("properties") or {})
                    props.update(value)
                    merged["properties"] = props
                elif key == "required":
                    merged["required"] = sorted(
                        set(merged.get("required") or [])
                        | set(value or []))
                elif key not in merged:
                    merged[key] = value
                elif merged[key] != value:
                    raise _UnsupportedSchema(
                        f"allOf branches conflict on {key!r}")
        return _gen_value(merged, rng, depth + 1)
    ptype = schema.get("type", "string")
    if isinstance(ptype, list):
        choices = [t for t in ptype if t != "null"] or list(ptype)
        ptype = rng.choice(choices)
    if ptype == "any":
        return rng.choice(["alpha", 7, True, None, "verify"])
    if ptype == "boolean":
        return rng.choice([True, False])
    if ptype in ("integer", "number"):
        lo, hi = _numeric_bounds(schema)
        excl_lo = schema.get("exclusiveMinimum")
        excl_hi = schema.get("exclusiveMaximum")
        strict_lo = excl_lo is True or isinstance(
            excl_lo, (int, float))
        strict_hi = excl_hi is True or isinstance(
            excl_hi, (int, float))
        if ptype == "integer":
            low_int = math.floor(lo) + 1 if strict_lo \
                and lo == math.floor(lo) else math.ceil(lo)
            high_int = math.ceil(hi) - 1 if strict_hi \
                and hi == math.ceil(hi) else math.floor(hi)
            if high_int < low_int:
                raise _UnsupportedSchema(
                    "no integer satisfies the declared bounds")
            picks = [low_int, high_int,
                     (low_int + high_int) // 2,
                     rng.randint(low_int, high_int)]
            value: float = rng.choice(picks)
        else:
            span = hi - lo
            picks = [lo, hi, lo + span / 2, rng.uniform(lo, hi)]
            if strict_lo:
                picks = [p if p > lo else lo + span / 4
                         for p in picks]
            if strict_hi:
                picks = [p if p < hi else hi - span / 4
                         for p in picks]
            value = round(rng.choice(picks), 4)
            if strict_lo and value <= lo:
                value = lo + span / 4
            if strict_hi and value >= hi:
                value = hi - span / 4
        multiple = schema.get("multipleOf")
        if isinstance(multiple, (int, float)) and multiple:
            value = round(value / multiple) * multiple
            if value < lo or value > hi \
                    or (strict_lo and value <= lo) \
                    or (strict_hi and value >= hi):
                value = math.ceil(lo / multiple) * multiple
                if strict_lo and value <= lo:
                    value += multiple
            if value > hi or (strict_hi and value >= hi):
                raise _UnsupportedSchema(
                    "no multipleOf value satisfies the bounds")
        return int(value) if ptype == "integer" else float(value)
    if ptype == "array":
        min_items = schema.get("minItems", 0)
        max_items = schema.get("maxItems", min_items + 3)
        if not isinstance(min_items, int):
            min_items = 0
        if not isinstance(max_items, int):
            max_items = min_items + 3
        count = rng.randint(min_items,
                            min(max_items, min_items + 3))
        prefix = schema.get("prefixItems") or []
        item_schema = schema.get("items") or {"type": "string"}
        items = []
        for index in range(count):
            sub = prefix[index] if index < len(prefix) \
                else item_schema
            items.append(_gen_value(sub, rng, depth + 1))
        if schema.get("uniqueItems"):
            encoded = [_canonical(item) for item in items]
            if len(set(encoded)) != len(encoded):
                raise _UnsupportedSchema(
                    "uniqueItems could not be generated")
        return items
    if ptype == "object":
        props = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        result: dict[str, Any] = {}
        for name in sorted(required):
            result[name] = _gen_value(
                props.get(name) or {}, rng, depth + 1)
        for name, sub in sorted(props.items()):
            if name not in result and rng.random() < 0.5:
                result[name] = _gen_value(
                    sub if isinstance(sub, dict) else {},
                    rng, depth + 1)
        min_props = schema.get("minProperties", 0)
        if isinstance(min_props, int) and len(result) < min_props:
            for name, sub in sorted(props.items()):
                if name not in result:
                    result[name] = _gen_value(
                        sub if isinstance(sub, dict) else {},
                        rng, depth + 1)
                if len(result) >= min_props:
                    break
            if len(result) < min_props:
                raise _UnsupportedSchema(
                    "minProperties exceeds declared properties")
        return result
    if ptype == "null":
        return None
    # string
    fmt = schema.get("format")
    min_len_pre = schema.get("minLength", 0)
    max_len_pre = schema.get("maxLength", MAX_STRING)
    if fmt in _SUPPORTED_FORMATS:
        value = _format_value(str(fmt), rng)
    elif schema.get("pattern"):
        value = ""
        for _attempt in range(32):
            candidate = _pattern_value(
                str(schema["pattern"]), rng,
                min_len_pre if isinstance(min_len_pre, int)
                else 0)
            if isinstance(min_len_pre, int) \
                    and len(candidate) < min_len_pre:
                continue
            if isinstance(max_len_pre, int) \
                    and len(candidate) > max_len_pre:
                continue
            value = candidate
            break
        if not value:
            raise _UnsupportedSchema(
                "pattern cannot satisfy minLength/maxLength")
    else:
        value = rng.choice(["alpha", "tide", "verify", "x",
                            "hello world", "Ünïcode", "a" * 64])
    min_len = schema.get("minLength", 0)
    max_len = schema.get("maxLength", MAX_STRING)
    if not isinstance(min_len, int):
        min_len = 0
    if not isinstance(max_len, int):
        max_len = MAX_STRING
    if len(value) > max_len:
        value = value[:max_len]
    if len(value) < min_len:
        if schema.get("pattern") or fmt:
            raise _UnsupportedSchema(
                "generated string shorter than minLength and "
                "padding would break pattern/format")
        value = value + "a" * (min_len - len(value))
    if len(value) > MAX_STRING:
        raise _UnsupportedSchema(
            f"string minLength {len(value)} exceeds harness "
            f"cap {MAX_STRING}")
    return value


def generate_cases(spec: Any, *, seed: int = 1,
                   count: int = 8) -> dict[str, Any]:
    s = normalize_spec(spec)
    count = _bounded_int(count, "count", 1, MAX_CASES)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}")
    input_schema = _input_schema(s)
    problems = _schema_problems(input_schema)
    if problems:
        return {**_err("unsupported input schema: "
                       + "; ".join(problems),
                       "unsupported_schema"),
                "tool": s["name"], "seed": seed,
                "requested_count": count, "case_count": 0,
                "shortfall": count, "cases": [],
                "proof_level": "unknown"}
    rng = random.Random(f"verify-fabric:{s['name']}:{seed}")
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    attempts = 0
    generation_failures = 0
    while len(cases) < count and attempts < count * 16:
        attempts += 1
        try:
            case = _gen_value(input_schema, rng)
        except _UnsupportedSchema as exc:
            return {**_err(f"unsupported input schema: {exc}",
                           "unsupported_schema"),
                    "tool": s["name"], "seed": seed,
                    "requested_count": count, "case_count": 0,
                    "shortfall": count, "cases": [],
                    "proof_level": "unknown"}
        if _validate_value(case, input_schema):
            generation_failures += 1
            continue
        key = _canonical(case)
        if key in seen:
            continue
        seen.add(key)
        cases.append(case)
    shortfall = count - len(cases)
    return {
        "ok": True, "tool": s["name"], "seed": seed,
        "cases": cases, "case_count": len(cases),
        "requested_count": count, "shortfall": shortfall,
        "attempts": attempts,
        "generation_failures": generation_failures,
        "deterministic": True,
        "note": "same tool+seed always regenerates these cases"
                + (f"; shortfall {shortfall}: fewer distinct "
                   "valid cases exist than requested"
                   if shortfall else ""),
    }


# ------------------------------------------------------------------
# Bounded execution. One total wall-clock budget per action, stop
# after the first timeout, exception text never echoed, result
# digests never published per-row (confirmation oracle).
# ------------------------------------------------------------------

def _call_bounded(fn: Callable[..., Any], args: dict[str, Any],
                  deadline_s: float) -> dict[str, Any]:
    started = time.monotonic()
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(fn, **copy.deepcopy(args))
    try:
        result = future.result(timeout=max(0.01, deadline_s))
    except FutureTimeout:
        pool.shutdown(wait=False)
        return {"outcome": "timeout",
                "elapsed_ms": int(
                    (time.monotonic() - started) * 1000),
                "detail": "deadline exceeded; worker thread "
                          "abandoned, not killed; execution stops"}
    except Exception as exc:  # noqa: BLE001 - harness records it
        pool.shutdown(wait=False)
        return {"outcome": "raised",
                "error_type": type(exc).__name__,
                "error_code": str(getattr(exc, "code", "") or ""),
                "signature_refusal": isinstance(exc, TypeError)
                and ("unexpected keyword argument" in str(exc)
                     or ("missing" in str(exc)
                         and "required" in str(exc))),
                "elapsed_ms": int(
                    (time.monotonic() - started) * 1000)}
    pool.shutdown(wait=False)
    elapsed = int((time.monotonic() - started) * 1000)
    try:
        encoded = _canonical(result)
    except _TooLarge:
        return {"outcome": "oversized_result",
                "detail": f"result exceeds {MAX_RESULT_BYTES} "
                          "bytes (encoding aborted at the cap)",
                "elapsed_ms": elapsed}
    except (TypeError, ValueError) as exc:
        return {"outcome": "unserializable",
                "error_type": type(exc).__name__,
                "elapsed_ms": elapsed}
    return {"outcome": "returned", "result": result,
            "_result_digest": hashlib.sha256(
                encoded.encode("utf-8")).hexdigest(),
            "result_bytes": len(encoded.encode("utf-8")),
            "elapsed_ms": elapsed}


def _result_problems(s: dict[str, Any], result: Any) -> list[str]:
    """A valid case must succeed and honour the declared protocol."""
    problems: list[str] = []
    if s["output_schema"]:
        problems.extend(
            "output_schema: " + problem for problem in
            _validate_value(result, s["output_schema"], "result"))
    if s["result_protocol"] == "raw":
        return problems
    # "" is the registry default: dict_ok behaviour.
    if not isinstance(result, dict):
        problems.append(
            f"result is {type(result).__name__}, not a dict_ok "
            "result object")
    elif result.get("ok") is not True:
        kind = result.get("error_kind") or result.get("code") or ""
        problems.append(
            "valid case did not succeed"
            + (f" (error_kind {kind!r})" if kind else
               " (ok is not True)"))
    return problems


def _refusal_kind(result: Any) -> str | None:
    """Typed refusal kind for a returned value, else None."""
    if not isinstance(result, dict) or result.get("ok") is not False:
        return None
    kind = str(result.get("error_kind") or result.get("code")
               or "").strip()
    if not kind:
        return None
    if kind.startswith(_NON_GRACEFUL_PREFIXES):
        return None
    if kind in _GRACEFUL_ERROR_KINDS or kind.endswith(
            (".failed", "_failed", ".invalid", "_invalid")):
        return kind
    return None


def _spec_digest(s: dict[str, Any]) -> str:
    return _sha({
        key: s[key] for key in (
            "name", "description", "capability",
            "action_capabilities", "properties", "required",
            "confirm", "kind", "annotations", "metadata",
            "needs_brain", "output_schema", "result_protocol",
            "effects", "deprecated", "version")})


def _implementation_identity(fn: Any, s: dict[str, Any]) -> dict:
    identity: dict[str, Any] = {
        "tool_version": s["version"],
        "module": getattr(fn, "__module__", "") or "",
        "qualname": getattr(fn, "__qualname__", "") or "",
    }
    code_hash = ""
    try:
        source = inspect.getsource(fn)
        code_hash = hashlib.sha256(
            source.encode("utf-8")).hexdigest()
    except (OSError, TypeError):
        code = getattr(fn, "__code__", None)
        if code is not None:
            code_hash = hashlib.sha256(
                code.co_code + repr(code.co_consts).encode()
            ).hexdigest()
    identity["code_sha256"] = code_hash
    return identity


def _receipt(s: dict[str, Any], action: str, seed: int,
             rows: list, findings: list, proof_level: str, *,
             bounds: dict[str, Any], requested: int,
             shortfall: int, implementation: dict,
             safety: dict[str, Any]) -> dict[str, Any]:
    body = {
        "receipt_version": RECEIPT_VERSION,
        "tool": s["name"], "action": action, "seed": seed,
        "bounds": bounds,
        "requested": requested, "rows": len(rows),
        "shortfall": shortfall,
        "findings": len(findings),
        "finding_codes": sorted({f["code"] for f in findings}),
        "passed": not findings,
        "proof_level": proof_level,
        "spec_sha256": _spec_digest(s),
        "implementation": implementation,
        "safety": {
            "safe_to_execute": safety["safe_to_execute"],
            "live_execution_allowed":
                safety["live_execution_allowed"],
        },
        # Aggregate digest over args/outcomes/result digests.
        # Per-row result digests are not published, so the receipt
        # is not a per-result confirmation oracle.
        "rows_sha256": _sha([
            {key: row.get(key) for key in (
                "case", "kind", "args", "outcome", "graceful",
                "deterministic", "_result_digest")}
            for row in rows]),
        "at": _now(),
        "organ": "verification_fabric",
        "claim": "internally consistent hash chain; "
                 "tamper-detecting only against an externally "
                 "anchored chain head",
    }
    body["receipt_sha256"] = _sha(body)
    return body


def _public_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: value for key, value in row.items()
             if not key.startswith("_")} for row in rows]


class _Budget:
    def __init__(self, total_budget_s: int) -> None:
        self.deadline = time.monotonic() + total_budget_s
        self.total = total_budget_s

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def call(self, fn: Callable[..., Any], args: dict[str, Any],
             deadline_s: int) -> dict[str, Any] | None:
        remaining = self.remaining()
        if remaining <= 0:
            return None
        return _call_bounded(fn, args, min(deadline_s, remaining))


def _execute_run(s: dict[str, Any], runner: Callable[..., Any],
                 proof_level: str, *, seed: int, count: int,
                 deadline_s: int, total_budget_s: int,
                 implementation: dict,
                 args_guard: Callable[[dict[str, Any]],
                                      str | None] | None = None,
                 ) -> dict[str, Any]:
    # args_guard may veto a generated case by name (live sweep
    # per-case capability rung): vetoed cases are skipped,
    # counted and named, never executed, never a finding.

    safety = safety_class(s)
    generated = generate_cases(s, seed=seed, count=count)
    if not generated.get("ok"):
        return {**generated, "proof_level": "unknown",
                "passed": False, "safety": safety}
    bounds = {"count": count, "deadline_s": deadline_s,
              "total_budget_s": total_budget_s,
              "max_result_bytes": MAX_RESULT_BYTES}
    budget = _Budget(total_budget_s)
    idempotent = _declared_idempotent(s)
    rows: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    if generated["shortfall"]:
        findings.append({
            "code": "case_shortfall",
            "detail": f"requested {count} distinct valid cases, "
                      f"only {generated['case_count']} exist/"
                      "were generated; proof covers fewer cases "
                      "than requested"})
    stopped = ""
    guarded = 0
    for index, case in enumerate(generated["cases"]):
        if args_guard is not None:
            veto = args_guard(copy.deepcopy(case))
            if veto:
                guarded += 1
                rows.append({"case": index, "args": case,
                             "outcome": "guarded_skip",
                             "guard": str(veto)[:300],
                             "elapsed_ms": 0})
                continue
        first = budget.call(runner, case, deadline_s)
        if first is None:
            stopped = "total_budget_exhausted"
            findings.append({
                "case": index, "code": stopped,
                "detail": f"total budget {total_budget_s}s "
                          "exhausted; remaining cases not run"})
            break
        row: dict[str, Any] = {
            "case": index, "args": case,
            "outcome": first["outcome"],
            "elapsed_ms": first["elapsed_ms"],
            "_result_digest": first.get("_result_digest", ""),
        }
        if first["outcome"] != "returned":
            findings.append({
                "case": index, "code": first["outcome"],
                "detail": first.get("detail")
                or first.get("error_type") or ""})
            rows.append(row)
            if first["outcome"] == "timeout":
                stopped = "timeout_stop"
                break
            continue
        problems = _result_problems(s, first["result"])
        for problem in problems:
            findings.append({"case": index,
                             "code": "valid_case_failed",
                             "detail": problem})
        if problems:
            rows.append(row)
            continue
        second = budget.call(runner, case, deadline_s)
        if second is None:
            findings.append({
                "case": index, "code": "total_budget_exhausted",
                "detail": "no budget left for the determinism "
                          "rerun"})
            rows.append(row)
            stopped = "total_budget_exhausted"
            break
        if second["outcome"] != "returned":
            findings.append({
                "case": index,
                "code": "second_run_" + second["outcome"],
                "detail": second.get("detail")
                or second.get("error_type") or ""})
            if second["outcome"] == "timeout":
                stopped = "timeout_stop"
        elif second["_result_digest"] != first["_result_digest"]:
            row["deterministic"] = False
            if idempotent is True:
                findings.append({
                    "case": index,
                    "code": "idempotency_violation",
                    "detail": "declared idempotent but same args "
                              "gave a different result on rerun"})
            else:
                row["determinism_note"] = (
                    "result varied on rerun; idempotency not "
                    "declared True, so this is recorded, not a "
                    "finding")
        else:
            row["deterministic"] = True
        rows.append(row)
        if stopped:
            break
    shortfall = count - len(rows)
    receipt = _receipt(
        s, "run", seed, rows, findings, proof_level,
        bounds=bounds, requested=count, shortfall=shortfall,
        implementation=implementation, safety=safety)
    executed_cases = len(rows) - guarded
    return {
        "ok": True, "tool": s["name"], "seed": seed,
        "cases_requested": count, "cases_run": executed_cases,
        "cases_generated": len(rows), "cases_guarded": guarded,
        "shortfall": shortfall, "stopped": stopped,
        "findings": findings, "rows": _public_rows(rows),
        "receipt": receipt, "proof_level": proof_level,
        # Nothing executed is not a pass, however clean the
        # guard log reads.
        "passed": bool(executed_cases) and not findings,
        "safety": safety, "bounds": bounds,
    }


def run_cases(spec: Any, fn: Callable[..., Any] | None = None, *,
              seed: int = 1, count: int = 8, deadline_s: int = 5,
              total_budget_s: int = DEFAULT_TOTAL_BUDGET_S,
              args_guard: Callable[[dict[str, Any]],
                                   str | None] | None = None,
              ) -> dict[str, Any]:
    """Fixture property run. Proof level is derived: always
    ``fixture`` here, whatever the spec claims. Live proof is
    minted only by the registry-dispatch path in
    :func:`verification_fabric`."""
    s = normalize_spec(spec)
    count, deadline_s, total_budget_s = _validate_bounds(
        count, deadline_s, total_budget_s)
    safety = safety_class(s)
    runner = fn if fn is not None else s["fn"]
    if not callable(runner):
        return {**_err(f"tool {s['name']!r} has no callable to "
                       "run; proof stays unknown", "no_runner"),
                "tool": s["name"], "proof_level": "unknown",
                "passed": False, "safety": safety}
    if not safety["safe_to_execute"]:
        return {"ok": False, "error_kind": "unsafe_to_execute",
                "error": "execution refused: "
                         + "; ".join(safety["blockers"]),
                "tool": s["name"], "safety": safety,
                "proof_level": "unknown", "passed": False,
                "organ": "verification_fabric"}
    return _execute_run(
        s, runner, "fixture", seed=seed, count=count,
        deadline_s=deadline_s, total_budget_s=total_budget_s,
        implementation=_implementation_identity(runner, s),
        args_guard=args_guard)


# ------------------------------------------------------------------
# Fuzz: contract-violating shapes must refuse with a typed refusal.
# Variants are generated only where they actually violate the
# declared contract; skipped shapes are named with the reason.
# ------------------------------------------------------------------

def _fuzz_variants(s: dict[str, Any], base: dict[str, Any],
                   ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    variants: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    verification = s["metadata"].get("verification")
    coercion = set()
    if isinstance(verification, dict):
        raw_coercion = verification.get("coercion") or []
        if isinstance(raw_coercion, (list, tuple)):
            coercion = {str(item) for item in raw_coercion}
    for req in s["required"]:
        variants.append({
            "kind": f"drop_required:{req}",
            "args": {k: v for k, v in base.items() if k != req}})
    variants.append({
        "kind": "unknown_argument",
        "args": {**base, "__verify_fabric_unknown__": True},
        "expected_accept": bool(
            isinstance(verification, dict)
            and verification.get("allow_unknown_args") is True),
    })
    wrong_by_type = {
        "string": 12345, "integer": "not-a-number",
        "number": "not-a-number", "boolean": "maybe",
        "array": "not-a-list", "object": [1, 2], "null": "x",
    }
    for pname, schema in sorted(s["properties"].items()):
        if not isinstance(schema, dict):
            continue
        ptype = schema.get("type")
        types = ptype if isinstance(ptype, list) else [ptype]
        concrete = [t for t in types if t in wrong_by_type]
        if concrete and "any" not in types:
            wrong = wrong_by_type[concrete[0]]
            if not any(_type_ok(wrong, str(t)) for t in types):
                kind = f"wrong_type:{pname}"
                variants.append({
                    "kind": kind, "args": {**base, pname: wrong},
                    "expected_accept": kind in coercion})
        else:
            skipped.append({
                "kind": f"wrong_type:{pname}",
                "reason": "type is any/undeclared, so no wrong "
                          "type exists"})
        if "string" in types:
            max_len = schema.get("maxLength")
            if isinstance(max_len, int) and max_len >= 0:
                kind = f"oversized_string:{pname}"
                variants.append({
                    "kind": kind,
                    "args": {**base,
                             pname: "z" * (max_len + 64)},
                    "expected_accept": kind in coercion})
            else:
                skipped.append({
                    "kind": f"oversized_string:{pname}",
                    "reason": "no maxLength declared, so a long "
                              "string violates nothing"})
            min_len = schema.get("minLength")
            if isinstance(min_len, int) and min_len > 0:
                kind = f"undersized_string:{pname}"
                variants.append({
                    "kind": kind,
                    "args": {**base, pname: "z" * (min_len - 1)},
                    "expected_accept": kind in coercion})
        if set(types) & {"integer", "number"}:
            lo, hi = schema.get("minimum"), schema.get("maximum")
            excl_lo = schema.get("exclusiveMinimum")
            excl_hi = schema.get("exclusiveMaximum")
            made = False
            if isinstance(lo, (int, float)):
                kind = f"below_minimum:{pname}"
                variants.append({
                    "kind": kind, "args": {**base, pname: lo - 1},
                    "expected_accept": kind in coercion})
                made = True
            elif isinstance(excl_lo, (int, float)):
                kind = f"below_minimum:{pname}"
                variants.append({
                    "kind": kind,
                    "args": {**base, pname: excl_lo},
                    "expected_accept": kind in coercion})
                made = True
            if isinstance(hi, (int, float)):
                kind = f"above_maximum:{pname}"
                variants.append({
                    "kind": kind, "args": {**base, pname: hi + 1},
                    "expected_accept": kind in coercion})
                made = True
            elif isinstance(excl_hi, (int, float)):
                kind = f"above_maximum:{pname}"
                variants.append({
                    "kind": kind,
                    "args": {**base, pname: excl_hi},
                    "expected_accept": kind in coercion})
                made = True
            if not made:
                skipped.append({
                    "kind": f"extreme_number:{pname}",
                    "reason": "no numeric bounds declared, so an "
                              "extreme number violates nothing"})
        enum = schema.get("enum")
        if isinstance(enum, list) and enum:
            kind = f"outside_enum:{pname}"
            variants.append({
                "kind": kind,
                "args": {**base,
                         pname: "__verify_fabric_outside_enum__"},
                "expected_accept": kind in coercion})
    return variants, skipped


def _execute_fuzz(s: dict[str, Any], runner: Callable[..., Any],
                  proof_level: str, *, seed: int, count: int,
                  deadline_s: int, total_budget_s: int,
                  implementation: dict) -> dict[str, Any]:
    safety = safety_class(s)
    generated = generate_cases(s, seed=seed, count=1)
    if not generated.get("ok") or not generated["cases"]:
        return {**generated, "proof_level": "unknown",
                "passed": False, "safety": safety}
    base = generated["cases"][0]
    # The base case itself must succeed, or fuzz refusals prove
    # nothing (a tool that refuses everything would pass).
    budget = _Budget(total_budget_s)
    bounds = {"count": count, "deadline_s": deadline_s,
              "total_budget_s": total_budget_s,
              "max_result_bytes": MAX_RESULT_BYTES}
    rows: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    base_outcome = budget.call(runner, base, deadline_s)
    if base_outcome is None:
        findings.append({"code": "total_budget_exhausted",
                         "detail": "no budget for the base case"})
        variants, skipped, truncated = [], [], []
    elif base_outcome["outcome"] != "returned" \
            or _result_problems(s, base_outcome["result"]):
        findings.append({
            "code": "fuzz_base_case_failed",
            "detail": "the valid base case did not succeed, so "
                      "fuzz refusals would prove nothing"})
        variants, skipped, truncated = [], [], []
    else:
        all_variants, skipped = _fuzz_variants(s, base)
        variants = all_variants[:count]
        truncated = [v["kind"] for v in all_variants[count:]]
        if truncated:
            findings.append({
                "code": "fuzz_truncated",
                "detail": f"{len(truncated)} variants not run "
                          f"(count cap {count}): "
                          + ", ".join(truncated)})
    stopped = ""
    for variant in variants:
        outcome = budget.call(runner, variant["args"], deadline_s)
        if outcome is None:
            stopped = "total_budget_exhausted"
            findings.append({
                "code": stopped, "kind": variant["kind"],
                "detail": f"total budget {total_budget_s}s "
                          "exhausted; remaining variants not run"})
            break
        graceful = False
        refusal_kind = ""
        if outcome["outcome"] == "raised" \
                and outcome.get("signature_refusal"):
            graceful, refusal_kind = True, "signature_typeerror"
        elif outcome["outcome"] == "returned":
            kind = _refusal_kind(outcome["result"])
            if kind:
                graceful, refusal_kind = True, kind
        expected_accept = bool(variant.get("expected_accept"))
        row = {
            "kind": variant["kind"], "args": variant["args"],
            "outcome": outcome["outcome"], "graceful": graceful,
            "refusal_kind": refusal_kind,
            "expected_accept": expected_accept,
            "elapsed_ms": outcome["elapsed_ms"],
            "_result_digest": outcome.get("_result_digest", ""),
        }
        rows.append(row)
        if expected_accept:
            if not graceful and outcome["outcome"] != "returned":
                findings.append({
                    "code": "fuzz_coerced_variant_crashed",
                    "kind": variant["kind"],
                    "detail": outcome.get("error_type")
                    or outcome.get("detail") or ""})
        elif not graceful:
            code = "fuzz_accepted" \
                if outcome["outcome"] == "returned" \
                else "fuzz_" + outcome["outcome"]
            findings.append({
                "code": code, "kind": variant["kind"],
                "detail": "contract-violating args were not "
                          "refused with a typed refusal"
                          if code == "fuzz_accepted" else
                          outcome.get("error_type")
                          or outcome.get("detail") or "",
                "args": variant["args"]})
        if outcome["outcome"] == "timeout":
            stopped = "timeout_stop"
            break
    requested = len(rows) + len(truncated) \
        if 'truncated' in locals() else len(rows)
    shortfall = requested - len(rows)
    receipt = _receipt(
        s, "fuzz", seed, rows, findings, proof_level,
        bounds=bounds, requested=requested, shortfall=shortfall,
        implementation=implementation, safety=safety)
    return {
        "ok": True, "tool": s["name"], "seed": seed,
        "variants_requested": requested,
        "variants_run": len(rows), "shortfall": shortfall,
        "truncated": truncated if 'truncated' in locals() else [],
        "skipped": skipped, "stopped": stopped,
        "findings": findings, "rows": _public_rows(rows),
        "receipt": receipt, "proof_level": proof_level,
        "passed": not findings, "safety": safety,
        "bounds": bounds,
    }


def fuzz_tool(spec: Any, fn: Callable[..., Any] | None = None, *,
              seed: int = 1, count: int = MAX_CASES,
              deadline_s: int = 5,
              total_budget_s: int = DEFAULT_TOTAL_BUDGET_S,
              ) -> dict[str, Any]:
    """Fixture fuzz run; proof level derived as ``fixture``."""
    s = normalize_spec(spec)
    count, deadline_s, total_budget_s = _validate_bounds(
        count, deadline_s, total_budget_s)
    safety = safety_class(s)
    runner = fn if fn is not None else s["fn"]
    if not callable(runner):
        return {**_err(f"tool {s['name']!r} has no callable to "
                       "fuzz; proof stays unknown", "no_runner"),
                "tool": s["name"], "proof_level": "unknown",
                "passed": False, "safety": safety}
    if not safety["safe_to_execute"]:
        return {"ok": False, "error_kind": "unsafe_to_execute",
                "error": "fuzz execution refused: "
                         + "; ".join(safety["blockers"]),
                "tool": s["name"], "safety": safety,
                "proof_level": "unknown", "passed": False,
                "organ": "verification_fabric"}
    return _execute_fuzz(
        s, runner, "fixture", seed=seed, count=count,
        deadline_s=deadline_s, total_budget_s=total_budget_s,
        implementation=_implementation_identity(runner, s))


# ------------------------------------------------------------------
# Mutation: score the harness against mutated contracts. Only a
# clean baseline can be scored, and a kill credits only the new,
# mutant-specific finding — never pre-existing dirt.
# ------------------------------------------------------------------

def _spec_as_dict(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": s["name"], "description": s["description"],
        "capability": s["capability"],
        "action_capabilities": dict(s["action_capabilities"]),
        "parameters": {"type": "object",
                       "properties": copy.deepcopy(s["properties"]),
                       "required": list(s["required"])},
        "annotations": dict(s["annotations"]),
        "metadata": copy.deepcopy(s["metadata"]),
        "needs_brain": s["needs_brain"], "confirm": s["confirm"],
        "kind": s["kind"], "output_schema": copy.deepcopy(
            s["output_schema"]),
        "result_protocol": s["result_protocol"],
        "effects": s["effects"], "deprecated": s["deprecated"],
        "version": s["version"], "fn": s["fn"],
    }


def mutate_contracts(spec: Any) -> dict[str, Any]:
    s = normalize_spec(spec)
    baseline = contract_check(s)
    baseline_codes = {f["code"] for f in baseline["findings"]}
    base = _spec_as_dict(s)
    mutants: list[tuple[str, str, dict[str, Any]]] = []

    def mutant(kind: str, expected: str, mutate: Callable) -> None:
        candidate = copy.deepcopy(base)
        # deepcopy drops fn identity semantics; restore it.
        candidate["fn"] = base["fn"]
        mutate(candidate)
        mutants.append((kind, expected, candidate))

    mutant("ghost_required", "required_undeclared",
           lambda m: m["parameters"].__setitem__(
               "required", list(s["required"])
               + ["__ghost_required__"]))
    if s["properties"]:
        first = sorted(s["properties"])[0]
        mutant("unknown_type", "unknown_type",
               lambda m, f=first: m["parameters"]["properties"]
               .__setitem__(f, {"type": "frobnicate"}))
        mutant("inverted_bounds", "invalid_schema",
               lambda m, f=first: m["parameters"]["properties"]
               .__setitem__(f, {"type": "integer", "minimum": 10,
                                 "maximum": 1}))
        mutant("unsupported_schema_keyword", "unsupported_schema",
               lambda m, f=first: m["parameters"]["properties"]
               .__setitem__(f, {"type": "string",
                                 "$ref": "#/defs/x"}))
    mutant("missing_capability", "missing_capability",
           lambda m: m.__setitem__("capability", ""))
    mutant("unknown_capability", "unknown_capability",
           lambda m: m.__setitem__("capability", "admin.root"))
    mutant("missing_description", "missing_description",
           lambda m: m.__setitem__("description", ""))
    mutant("annotation_contradiction", "annotation_contradiction",
           lambda m: m.__setitem__(
               "annotations", {"read_only": True,
                               "destructive": True}))
    mutant("graph_garbage", "graph_unknown_dimension",
           lambda m: m.__setitem__(
               "metadata", {"graph": {"inputs": 123,
                                      "bogus": True}}))
    mutant("action_capability_unknown", "unknown_capability",
           lambda m: m.__setitem__(
               "action_capabilities", {"run": "admin.root"}))
    mutant("deprecated_tool", "deprecated_tool",
           lambda m: m.__setitem__("deprecated", True))
    mutant("unknown_result_protocol", "unknown_result_protocol",
           lambda m: m.__setitem__("result_protocol", "whatever"))
    mutant("unknown_effects_bits", "unknown_effects_bits",
           lambda m: m.__setitem__("effects", 1 << 20))
    mutant("unsupported_output_schema",
           "unsupported_output_schema",
           lambda m: m.__setitem__(
               "output_schema", {"type": "object",
                                 "propertyNames": {"type": "string"}}))
    rows = []
    for kind, expected, candidate in mutants:
        verdict = contract_check(candidate)
        codes = {f["code"] for f in verdict["findings"]}
        new_codes = sorted(codes - baseline_codes)
        rows.append({
            "mutant": kind, "expected_code": expected,
            "killed": expected in new_codes,
            "new_findings": new_codes,
            "findings": sorted(codes),
        })
    killed = sum(1 for row in rows if row["killed"])
    clean = baseline["contract_clean"]
    return {
        "ok": True, "tool": s["name"], "mutants": rows,
        "mutants_total": len(rows), "mutants_killed": killed,
        "baseline_clean": clean,
        "baseline_findings": baseline["findings"],
        "mutation_score": (killed / len(rows))
        if clean and rows else None,
        "proof_level": "fixture",
        "note": "mutation score grades the harness, not the tool; "
                "a dirty baseline is not scored (pre-existing "
                "findings never credit a kill)",
    }


# ------------------------------------------------------------------
# Failure minimization
# ------------------------------------------------------------------

def minimize_case(args: dict[str, Any],
                  still_fails: Callable[[dict[str, Any]], bool],
                  *, max_probes: int = 64) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    max_probes = _bounded_int(max_probes, "max_probes", 1, 256)
    probes = 0

    def probe(candidate: dict[str, Any]) -> bool:
        nonlocal probes
        if probes >= max_probes:
            return False
        probes += 1
        try:
            return bool(still_fails(copy.deepcopy(candidate)))
        except Exception:  # noqa: BLE001 - predicate crash = no
            return False

    if not probe(args):
        return {"ok": True, "minimized": None, "probes": probes,
                "note": "original case does not reproduce; "
                        "nothing to minimize"}
    current = copy.deepcopy(args)
    changed = True
    while changed and probes < max_probes:
        changed = False
        for key in list(current):
            candidate = {k: v for k, v in current.items()
                         if k != key}
            if probe(candidate):
                current, changed = candidate, True
        for key, value in list(current.items()):
            shrunk = _shrink(value)
            if _canonical(shrunk) != _canonical(value):
                candidate = dict(current)
                candidate[key] = shrunk
                if probe(candidate):
                    current, changed = candidate, True
    return {"ok": True, "minimized": current, "probes": probes,
            "original_keys": sorted(args),
            "minimized_keys": sorted(current)}


def _shrink(value: Any) -> Any:
    if isinstance(value, str) and len(value) > 1:
        return value[: max(1, len(value) // 2)]
    if isinstance(value, list) and value:
        return value[: len(value) // 2]
    if isinstance(value, dict) and value:
        keys = sorted(value, key=str)
        return {k: value[k] for k in keys[: len(keys) // 2]}
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value not in (0.0,):
        return value / 2
    if isinstance(value, int) and value not in (0,):
        return int(value / 2)
    return value


# ------------------------------------------------------------------
# Receipts: hash-chained, recomputed on verify. Internally
# consistent; tamper-detecting only against an anchored head.
# ------------------------------------------------------------------

def _receipt_body(entry: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in entry.items()
            if key not in ("receipt_sha256", "previous_sha256",
                           "chain_sha256")}


def _receipt_valid(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("receipt_version") != RECEIPT_VERSION:
        return False
    if entry.get("proof_level") not in PROOF_LEVELS:
        return False
    if entry.get("organ") != "verification_fabric":
        return False
    for key in ("tool", "action", "seed", "bounds", "requested",
                "rows", "shortfall", "findings", "finding_codes",
                "passed", "spec_sha256", "implementation",
                "rows_sha256", "at"):
        if key not in entry:
            return False
    try:
        return entry.get("receipt_sha256") == _sha(
            _receipt_body(entry))
    except (TypeError, ValueError, _TooLarge):
        return False


def chain_receipts(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    previous = "genesis"
    chained = []
    for index, receipt in enumerate(receipts):
        if not _receipt_valid(receipt):
            return {**_err(
                f"receipt {index} does not recompute from its "
                "body; refusing to chain an unverifiable receipt",
                "invalid_receipt"),
                "chain_valid": False, "broken_at": index}
        entry = dict(receipt)
        entry["previous_sha256"] = previous
        entry["chain_sha256"] = _sha(
            {"previous": previous,
             "receipt": receipt["receipt_sha256"]})
        previous = entry["chain_sha256"]
        chained.append(entry)
    return {"ok": True, "receipts": chained,
            "chain_head": previous, "count": len(chained),
            "claim": "internally consistent; anchor chain_head "
                     "externally for tamper evidence"}


def verify_chain(chained: list[dict[str, Any]]) -> dict[str, Any]:
    previous = "genesis"
    for index, entry in enumerate(chained):
        if not _receipt_valid(entry):
            return {"ok": True, "chain_valid": False,
                    "broken_at": index,
                    "reason": "receipt body does not recompute "
                              "to receipt_sha256"}
        expected = _sha({"previous": previous,
                         "receipt": entry["receipt_sha256"]})
        if entry.get("previous_sha256") != previous \
                or entry.get("chain_sha256") != expected:
            return {"ok": True, "chain_valid": False,
                    "broken_at": index,
                    "reason": "chain link mismatch"}
        previous = expected
    return {"ok": True, "chain_valid": True,
            "chain_head": previous, "count": len(chained),
            "claim": "internally consistent; tamper-detecting "
                     "only against an externally anchored "
                     "chain head"}


# ------------------------------------------------------------------
# Live registry adapter (cached; dispatch, never direct fn calls)
# ------------------------------------------------------------------

_REGISTRY_CACHE: dict[str, Any] = {}
_REGISTRY_LOCK = threading.Lock()


def _live_registry() -> Any:
    with _REGISTRY_LOCK:
        registry = _REGISTRY_CACHE.get("registry")
        if registry is None:
            from .registry import ToolRegistry
            registry = ToolRegistry()
            registry.register_builtins()
            _REGISTRY_CACHE["registry"] = registry
            _REGISTRY_CACHE["built_at"] = _now()
        return registry


def _reset_live_registry_cache() -> None:
    with _REGISTRY_LOCK:
        _REGISTRY_CACHE.clear()


def _live_runner(registry: Any, s: dict[str, Any],
                 ) -> Callable[..., Any]:
    """Dispatch through ToolRegistry.call with an explicit grant
    of exactly the declared local read rungs. Capability,
    confirmation, audit, validation, lease and result-cap gates
    all apply; the raw fn is never called."""
    from ..core.policy import CapabilitySet
    grants = {s["capability"]} | set(
        s["action_capabilities"].values())
    grants.discard("none")
    capabilities = CapabilitySet.of(*sorted(grants))

    def runner(**kwargs: Any) -> Any:
        outcome = registry.call(
            s["name"], actor="verification_fabric",
            capabilities=capabilities, **kwargs)
        if getattr(outcome, "ok", False):
            return outcome.value
        error = getattr(outcome, "error", None)
        code = str(getattr(error, "code", "") or "tool.error")
        return {"ok": False, "error_kind": code,
                "error": code}

    return runner


# ------------------------------------------------------------------
# Registry sweep: deterministic, bounded, reservation-first
# ------------------------------------------------------------------

def _build_live_registry() -> Any:
    """The one provenance seam: only a registry obtained here
    (the cached live registry, built via register_builtins)
    earns ``proof_level="live"``; anything injected by a caller
    is fixture proof, never relabeled."""
    return _live_registry()


def _handler_identity(fn: Any) -> dict[str, Any]:
    if not callable(fn):
        return {"handler_resolved": False, "handler": None,
                "handler_sha256": None}
    module = str(getattr(fn, "__module__", "") or "")
    qualname = str(getattr(fn, "__qualname__", "")
                   or getattr(fn, "__name__", "")
                   or type(fn).__name__)
    identity = f"{module}.{qualname}" if module else qualname
    return {"handler_resolved": True, "handler": identity,
            # Identity binding, not a code hash: it proves which
            # callable was resolved, not that its body is unchanged.
            "handler_sha256": _sha({"handler": identity})}


def _capability_for(raw_spec: Any, normalized: dict[str, Any],
                    args: dict[str, Any]) -> str:
    """Declared rung for one call, mirroring ToolSpec.capability_for
    (action:sub, action, @param~regex, @param, *, headline)."""
    method = getattr(raw_spec, "capability_for", None)
    if callable(method):
        return str(method(dict(args)) or "")
    rungs = normalized.get("action_capabilities") or {}
    if not rungs:
        return normalized["capability"]
    action = str(args.get("action") or "").strip().lower()
    sub = str(args.get("sub") or "").strip().lower()
    if action and sub and f"{action}:{sub}" in rungs:
        return rungs[f"{action}:{sub}"]
    if action and action in rungs:
        return rungs[action]
    for key, rung in rungs.items():
        if not key.startswith("@"):
            continue
        param, tilde, pattern = key[1:].partition("~")
        value = args.get(param)
        if tilde:
            if value is not None and re.search(
                    pattern, str(value), re.IGNORECASE):
                return rung
        elif value is True or (
                value is not None
                and str(value).strip().lower()
                not in ("", "false", "0", "none")):
            return rung
    return rungs.get("*") or normalized["capability"]


def resolve_registry(registry: Any) -> dict[str, Any]:
    """Resolve specs + handlers through the registry's public API.

    ``names()``/``get()`` are the contract; ``_tools`` is only a
    fallback for registry-like objects without them. Failed
    modules are read through ``failed_modules()`` when present so
    a partial registry is named partial, never presented whole.
    A name that does not resolve to a spec stays in the sweep as
    an unresolved row with blockers, not a crash or a silent drop.
    """
    names_fn = getattr(registry, "names", None)
    get_fn = getattr(registry, "get", None)
    tools_map = getattr(registry, "_tools", None)
    if callable(names_fn):
        names = list(names_fn())
        source = "names()/get()"
    elif isinstance(tools_map, dict):
        names = sorted(tools_map)
        source = "_tools fallback (no names() API)"
    elif isinstance(registry, dict):
        names = sorted(registry)
        source = "dict registry"
    else:
        raise ValueError(
            "registry object exposes neither names() nor _tools; "
            "cannot resolve live specs")
    if len(set(names)) != len(names):
        raise ValueError(
            "registry names() returned duplicates; refused, "
            "selection must be unambiguous")
    specs: dict[str, dict[str, Any]] = {}
    raw_specs: dict[str, Any] = {}
    unresolved: list[dict[str, str]] = []
    for name in names:
        raw = None
        error = ""
        try:
            if callable(get_fn):
                raw = get_fn(name)
            elif isinstance(tools_map, dict):
                raw = tools_map.get(name)
            elif isinstance(registry, dict):
                raw = registry.get(name)
        except Exception as exc:  # noqa: BLE001 - named per tool
            error = f"{type(exc).__name__}: {exc}"[:300]
        if raw is None:
            unresolved.append({
                "tool": str(name),
                "error": error or "get() returned no spec"})
            raw = {"name": str(name), "description": "",
                   "capability": "", "fn": None,
                   "needs_brain": None, "annotations": {}}
        raw_specs[str(name)] = raw
        specs[str(name)] = normalize_spec(raw)
    failed: list[dict[str, str]] | None = None
    failed_fn = getattr(registry, "failed_modules", None)
    if callable(failed_fn):
        try:
            failed = [{
                "module": str(entry.get("module", ""))[:200],
                "error": str(entry.get("error", ""))[:300],
            } for entry in list(failed_fn() or [])
                if isinstance(entry, dict)]
        except Exception as exc:  # noqa: BLE001 - named, not hidden
            failed = [{"module": "<failed_modules()>",
                       "error": f"{type(exc).__name__}: {exc}"[:300]}]
    incidents = None
    incidents_fn = getattr(registry, "incident_counts", None)
    if callable(incidents_fn):
        try:
            counts = incidents_fn()
            if isinstance(counts, dict):
                incidents = {str(k): int(v)
                             for k, v in counts.items()}
        except Exception:  # noqa: BLE001 - optional telemetry
            incidents = None
    return {
        "names": [str(n) for n in names], "specs": specs,
        "raw_specs": raw_specs, "unresolved": unresolved,
        "failed_modules": failed, "incident_counts": incidents,
        "resolution_source": source,
    }


def _blocker_kind(blocker: str) -> str:
    for prefix, kind in (
            ("read_only", "read_only_undeclared"),
            ("capability ", "capability_not_read_rung"),
            ("action ", "strong_action_rungs"),
            ("live execution requires", "live_not_opted_in"),
            ("verify_fabric never", "self_execution"),
            ("malformed", "malformed_spec"),
            ("effects ", "mutating_effects"),
            ("annotations contradict", "annotation_contradiction"),
            ("tool requires confirmation", "confirmation_required"),
            ("needs_brain", "needs_brain_undeclared_or_true"),
            ("declared destructive", "destructive"),
            ("tool is deprecated", "deprecated"),
            ("action_capabilities", "strong_action_rungs"),
            ("no callable handler", "no_handler"),
            ("contract findings", "contract_findings"),
            ("handler unresolved", "handler_unresolved")):
        if blocker.startswith(prefix):
            return kind
    return "other"


def live_registry_sweep(
        registry: Any = None, *, execute: bool = False,
        seed: int = 1, count: int = 4, deadline_s: int = 5,
        sweep_deadline_s: int = 60,
        cap: int = DEFAULT_LIVE_SWEEP_CAP, offset: int = 0,
        names: Any = None, ledger: Any = None,
        append_ledger: bool = False, now: str | None = None,
        _monotonic: Callable[[], float] = time.monotonic,
        ) -> dict[str, Any]:
    """Bounded proof sweep over a resolved registry.

    With no ``registry`` the real registry is built here and
    executed handlers earn ``proof_level="live"``. An injected
    registry executes the same way but earns ``fixture`` — the
    provenance is recorded, never upgraded. Only safety-eligible
    tools execute (per-case capability rungs guarded); the rest
    are contract-only with named blockers and proof ``unknown``.
    ``append_ledger`` records one ledger entry per selected tool
    and requires an executing sweep plus a ledger; refusing both
    misuses beats silently dropping or inventing entries.
    Adapted to the fixed fabric: live execution is only for
    allowlisted/author-opted-in tools dispatched through
    ``ToolRegistry.call`` (a merely safe live tool stays
    contract-only), declared non-read action rungs block a tool
    outright, and the per-case guard additionally vetoes any
    case whose declared ``capability_for`` rung is not a local
    read rung. Ledger entries ride action ``sweep_run`` (the
    ledger's executed-outcome label rule); the sweep surface
    itself is labelled live_sweep/live_sweep_run.
    """
    if append_ledger and not execute:
        raise ValueError(
            "append_ledger requires execute=True; a contract "
            "sweep records nothing")
    if append_ledger and ledger is None:
        raise ValueError(
            "append_ledger=True needs a ledger to append to; "
            "refused rather than silently dropping entries")
    provenance = ("live_registry" if registry is None
                  else "injected_registry")
    proof_level = "live" if registry is None else "fixture"
    if registry is None:
        registry = _build_live_registry()
    resolved = resolve_registry(registry)
    specs = resolved["specs"]
    unresolved = {row["tool"]: row["error"]
                  for row in resolved["unresolved"]}
    guards: dict[str, Any] = {}
    row_extra: dict[str, Any] = {}
    provenance_fn = getattr(registry, "needs_brain_provenance",
                            None)
    for name, normalized in specs.items():
        raw = resolved["raw_specs"][name]

        def guard(args: dict[str, Any], _raw: Any = raw,
                  _norm: dict[str, Any] = normalized,
                  ) -> str | None:
            try:
                rung = _capability_for(_raw, _norm, args)
            except Exception as exc:  # noqa: BLE001 - veto named
                return (f"capability_for raised "
                        f"{type(exc).__name__}: {exc}; case "
                        "skipped, not executed")[:300]
            if rung not in READ_CAPABILITIES:
                return (f"case capability rung {rung!r} is not "
                        "a read rung; skipped, not executed")
            return None

        guards[name] = guard
        extra = _handler_identity(normalized["fn"])
        extra["needs_brain_declared"] = normalized["needs_brain"]
        if name in unresolved:
            extra["handler_resolved"] = False
            extra["resolution_error"] = unresolved[name]
        if callable(provenance_fn):
            try:
                source, evidence = provenance_fn(name)
                extra["needs_brain_provenance"] = {
                    "source": str(source),
                    "evidence": str(evidence)[:300]}
            except Exception:  # noqa: BLE001 - optional seam
                extra["needs_brain_provenance"] = {
                    "source": "unreported", "evidence": ""}
        row_extra[name] = extra
    # Unresolved names must read as blockers, not just findings.
    for name in unresolved:
        row_extra[name]["blockers_extra"] = [
            f"handler unresolved: {unresolved[name]}"]
    fingerprint = _sha([{
        "tool": name,
        "contract_hash": contract_hash(specs[name]),
        "handler": row_extra[name]["handler"],
    } for name in sorted(specs)])
    sweep = sweep_registry(
        specs, seed=seed, count=count, deadline_s=deadline_s,
        sweep_deadline_s=sweep_deadline_s, cap=cap,
        offset=offset, names=names, execute=execute,
        ledger=ledger if append_ledger else None, now=now,
        live_registry=(registry
                       if provenance == "live_registry"
                       else None),
        known_capabilities=getattr(
            registry, "_capability_extensions", set()),
        _monotonic=_monotonic, _guards=guards,
        _row_extra=row_extra,
        _action_label=("live_sweep_run" if execute
                       else "live_sweep"))
    for row in sweep["rows"]:
        extra_blockers = row.pop("blockers_extra", [])
        if extra_blockers:
            row["blockers"] = extra_blockers + row["blockers"]
            row["eligible_to_execute"] = False
    failed = resolved["failed_modules"]
    histogram: dict[str, int] = {}
    for row in sweep["rows"]:
        for blocker in row["blockers"]:
            kind = _blocker_kind(blocker)
            histogram[kind] = histogram.get(kind, 0) + 1
    summary = {
        "registry_tools": len(specs),
        "handlers_resolved": sum(
            1 for extra in row_extra.values()
            if extra["handler_resolved"]),
        "unresolved": len(unresolved),
        "failed_modules": (len(failed) if failed is not None
                           else None),
        "registry_complete": (not failed
                              if failed is not None else None),
        "selected": sweep["selected"],
        "truncated": sweep["truncated"],
        "next_offset": sweep["next_offset"],
        "eligible_to_execute": sweep["eligible_to_execute"],
        "executed": sweep["executed"],
        "by_outcome": sweep["by_outcome"],
        "by_proof_level": sweep["by_proof_level"],
        "blocker_histogram": dict(sorted(histogram.items())),
        "ledger_appended": sum(
            1 for row in sweep["rows"] if "ledger_seq" in row),
    }
    receipt_hash = _sha({
        "provenance": provenance,
        "registry_fingerprint": fingerprint,
        "seed": seed, "execute": bool(execute),
        "summary": summary,
        "sweep_receipt_sha256": sweep["sweep_receipt_sha256"]})
    return {
        **sweep,
        "provenance": provenance,
        "registry": {
            "tools": len(specs),
            "fingerprint_sha256": fingerprint,
            "resolution_source": resolved["resolution_source"],
            "failed_modules": (failed[:64]
                               if failed is not None else None),
            "failed_modules_truncated": (
                max(0, len(failed) - 64)
                if failed is not None else None),
            "incident_counts": resolved["incident_counts"],
            "unresolved": resolved["unresolved"][:64],
        },
        "summary": summary,
        "live_sweep_receipt_sha256": receipt_hash,
        "honesty": (
            f"provenance {provenance}: executed proof is "
            f"{proof_level}, contract-only proof stays unknown, "
            "fixture is never relabeled live; "
            + ("failed registry modules are named above and "
               "proof covers resolved tools only"
               if failed else
               "no failed registry modules reported"
               if failed is not None else
               "registry does not report failed modules; "
               "completeness is unreported, not assumed")
            + "; handler_sha256 binds handler identity, "
              "not handler code"),
    }



def sweep_registry(specs: Any, *, seed: int = 1, count: int = 4,
                   deadline_s: int = 5, sweep_deadline_s: int = 60,
                   cap: int = MAX_SWEEP_TOOLS, offset: int = 0,
                   names: Any = None, execute: bool = False,
                   ledger: Any = None, live_registry: Any = None,
                   now: str | None = None,
                   known_capabilities: Any = None,
                   _monotonic: Callable[[], float] = time.monotonic,
                   _guards: dict[str, Any] | None = None,
                   _row_extra: dict[str, Any] | None = None,
                   _action_label: str | None = None,
                   ) -> dict[str, Any]:
    """Deterministic bounded sweep over registry tools.

    Selection is name-sorted; ``offset``/``cap`` slice it and any
    truncation is named with the next offset, never silent. Caps
    out of bounds refuse, never clamp. Every selected tool gets a
    contract check. Execution happens only when ``execute`` is
    set AND the tool is eligible with a clean contract: fixture
    specs must be safety-eligible with a callable (proof
    ``fixture``); a live registry sweep must be allowlisted or
    author-opted-in and dispatches through ``ToolRegistry.call``
    (proof ``live``). Proof provenance is derived from the mode,
    never caller-supplied. Everything else is contract-only,
    proof unknown.

    ``sweep_deadline_s`` is a hard budget shared by every case
    call, not a starting gate: a tool that starts inside it gets
    only the time left, and exhausting it mid-tool is the named
    outcome ``deadline_exceeded``, never a pass. When a ledger
    is supplied, capacity for the whole selection is reserved
    before anything executes and one entry per selected tool is
    appended; a cap refusal leaves no partial execution or
    partial appends.
    """
    cap = _bounded_int(cap, "cap", 1, MAX_SWEEP_TOOLS)
    offset = _bounded_int(offset, "offset", 0, MAX_SWEEP_TOOLS)
    count = _bounded_int(count, "count", 1, MAX_CASES)
    deadline_s = _bounded_int(deadline_s, "deadline_s", 1,
                              MAX_DEADLINE_S)
    sweep_deadline_s = _bounded_int(
        sweep_deadline_s, "sweep_deadline_s", 1,
        MAX_SWEEP_DEADLINE_S)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}")
    if now is not None:
        _parse_time(now)
    live = live_registry is not None
    proof_level = "live" if live else "fixture"
    if isinstance(specs, dict):
        spec_list = list(specs.values())
    else:
        spec_list = list(specs or [])
    normalized = [normalize_spec(spec) for spec in spec_list]
    by_name: dict[str, dict[str, Any]] = {}
    for spec in normalized:
        if spec["name"] in by_name:
            raise ValueError(
                f"duplicate tool name {spec['name']!r} in sweep "
                "input; refused, selection must be unambiguous")
        by_name[spec["name"]] = spec
    ordered = [by_name[name] for name in sorted(by_name)]
    total = len(ordered)
    if names is not None:
        if not isinstance(names, (list, tuple)) or not all(
                isinstance(n, str) for n in names):
            raise ValueError("names must be a list of tool names")
        if len(set(names)) != len(names):
            raise ValueError(
                "names contains duplicates; refused, selection "
                "must be unambiguous")
        unknown = sorted(set(names) - set(by_name))
        if unknown:
            raise ValueError(
                "names not in registry, refused: "
                + ", ".join(unknown))
        wanted = set(names)
        ordered = [spec for spec in ordered
                   if spec["name"] in wanted]
    selected = ordered[offset:offset + cap]
    truncated = len(ordered) - offset - len(selected)
    # Reserve ledger capacity for the WHOLE selection before any
    # tool executes (see ProofLedger.reservation).
    with contextlib.ExitStack() as stack:
        reservation = None
        if ledger is not None:
            if hasattr(ledger, "reservation"):
                reservation = stack.enter_context(
                    ledger.reservation(len(selected)))
            else:
                remaining_slots = MAX_LEDGER_ENTRIES - len(
                    ledger.entries())
                if len(selected) > remaining_slots:
                    raise ValueError(
                        f"sweep selected {len(selected)} tools "
                        f"but the proof ledger has "
                        f"{remaining_slots} of "
                        f"{MAX_LEDGER_ENTRIES} entries left; "
                        "refused before executing anything, "
                        "never partially recorded")
        started = _monotonic()
        rows: list[dict[str, Any]] = []
        for spec in selected:
            name = spec["name"]
            chash = contract_hash(spec)
            contract = contract_check(
                spec, known_capabilities=known_capabilities)
            safety = contract["safety"]
            if live:
                eligible = bool(
                    safety["live_execution_allowed"])
                blockers = list(safety["live_blockers"])
            else:
                eligible = bool(safety["safe_to_execute"]
                                and callable(spec["fn"]))
                blockers = list(safety["blockers"])
                if safety["safe_to_execute"] \
                        and not callable(spec["fn"]):
                    blockers.append(
                        "no callable handler to execute")
            row: dict[str, Any] = {
                "tool": name, "contract_hash": chash,
                "contract_clean": contract["contract_clean"],
                "findings": [f["code"]
                             for f in contract["findings"]],
                "eligible_to_execute": eligible,
                "blockers": blockers,
                "executed": False, "proof_level": "unknown",
            }
            if _row_extra and name in _row_extra:
                row.update(_row_extra[name])
            remaining = sweep_deadline_s - (_monotonic() - started)
            if not contract["contract_clean"]:
                row["outcome"] = "contract_findings"
            elif not execute or not eligible:
                row["outcome"] = "contract_only"
                if execute and not eligible:
                    row["execution_refused"] = blockers
            elif remaining <= 0:
                row["outcome"] = "deadline_skipped"
                row["note"] = (
                    f"sweep deadline {sweep_deadline_s}s "
                    "exceeded before this tool; named, not "
                    "executed, proof stays unknown")
            else:
                if live:
                    runner = _live_runner(live_registry, spec)
                    implementation = _implementation_identity(
                        spec["fn"], spec)
                    implementation["dispatch"] = \
                        "ToolRegistry.call"
                else:
                    runner = spec["fn"]
                    implementation = _implementation_identity(
                        runner, spec)
                # The sweep deadline bounds the run itself:
                # the tool's total budget is only the time
                # left in the sweep, shared across its cases.
                run = _execute_run(
                    spec, runner, proof_level, seed=seed,
                    count=count, deadline_s=deadline_s,
                    total_budget_s=remaining,
                    implementation=implementation,
                    args_guard=(_guards or {}).get(name))
                row["cases_run"] = run.get("cases_run", 0)
                row["cases_guarded"] = run.get(
                    "cases_guarded", 0)
                row["run_findings"] = [
                    f["code"] for f in run.get("findings", [])]
                if not run.get("receipt"):
                    # Generation refused (unsupported schema
                    # etc.): nothing executed, proof unknown.
                    row["outcome"] = "contract_findings"
                    row["findings"] = sorted(
                        set(row["findings"])
                        | set(row["run_findings"]))
                elif not run.get("cases_run"):
                    # Every generated case was guard-vetoed:
                    # nothing executed, no proof earned.
                    row["outcome"] = "contract_only"
                    row["execution_refused"] = sorted({
                        r.get("guard", "guarded")
                        for r in run.get("rows", [])
                        if r.get("outcome") == "guarded_skip"})
                else:
                    row["executed"] = True
                    row["proof_level"] = proof_level
                    row["receipt"] = run["receipt"]
                    elapsed = _monotonic() - started
                    if "total_budget_exhausted" in \
                            row["run_findings"] or (
                            run.get("stopped") == "timeout_stop"
                            and elapsed >= sweep_deadline_s - 0.05):
                        row["outcome"] = "deadline_exceeded"
                        row["note"] = (
                            f"sweep deadline "
                            f"{sweep_deadline_s}s exhausted "
                            "during this tool; partial run is "
                            "a finding, never a pass")
                    else:
                        row["outcome"] = (
                            "passed" if run.get("passed")
                            else "findings")
            receipt = row.get("receipt") or {}
            row["receipt_sha256"] = \
                receipt.get("receipt_sha256") or _sha({
                    "tool": name, "contract_hash": chash,
                    "seed": seed, "outcome": row["outcome"],
                    "finding_codes": row["findings"],
                    "proof_level": row["proof_level"],
                    "organ": "verification_fabric"})
            if ledger is not None:
                append_kwargs: dict[str, Any] = {}
                if reservation is not None:
                    append_kwargs["_reservation"] = reservation
                entry = ledger.append(
                    tool=name, contract_hash=chash, seed=seed,
                    proof_level=row["proof_level"],
                    outcome=row["outcome"],
                    receipt_hash=row["receipt_sha256"],
                    action="sweep_run" if execute else "sweep",
                    recorded_at=now, **append_kwargs)
                row["ledger_seq"] = entry["seq"]
                row["ledger_entry_hash"] = entry["entry_hash"]
            rows.append(row)
        by_outcome = {outcome: 0 for outcome in SWEEP_OUTCOMES}
        by_proof = {level: 0 for level in PROOF_LEVELS}
        for row in rows:
            by_outcome[row["outcome"]] += 1
            by_proof[row["proof_level"]] += 1
        action_label = _action_label or (
            "sweep_run" if execute else "sweep")
        return {
            "ok": True, "organ": "verification_fabric",
            "action": action_label,
            "sweep_receipt_sha256": _sha({
                "action": action_label, "seed": seed,
                "execute": bool(execute), "offset": offset,
                "cap": cap, "count": count,
                "rows": [{
                    "tool": r["tool"],
                    "contract_hash": r["contract_hash"],
                    "outcome": r["outcome"],
                    "proof_level": r["proof_level"],
                    "executed": r["executed"],
                    "receipt_sha256": r["receipt_sha256"],
                } for r in rows]}),
            "mode": "live" if live else "fixture",
            "seed": seed, "execute": bool(execute),
            "registry_tools": total,
            "considered": len(ordered),
            "offset": offset, "cap": cap,
            "selected": len(rows),
            "truncated": max(0, truncated),
            "next_offset": (offset + len(rows)
                            if truncated > 0 else None),
            "eligible_to_execute": sum(
                1 for r in rows if r["eligible_to_execute"]),
            "executed": sum(1 for r in rows if r["executed"]),
            "contract_clean": sum(
                1 for r in rows if r["contract_clean"]),
            "by_outcome": by_outcome, "by_proof_level": by_proof,
            "bounds": {"cap": cap, "count": count,
                       "deadline_s": deadline_s,
                       "sweep_deadline_s": sweep_deadline_s},
            "elapsed_ms": int((_monotonic() - started) * 1000),
            "rows": rows,
            "honesty": "contract-only tools keep proof_level "
                       "unknown; executed proof is labelled "
                       f"{proof_level} by derived provenance, "
                       "never upgraded; receipts and ledger "
                       "entries are unauthenticated recorded "
                       "claims (unkeyed hash chain)",
        }


# ------------------------------------------------------------------
# Contract identity + proof ledger: append-only in process,
# extend-only import, unkeyed hash chain (recorded claims)
# ------------------------------------------------------------------

def contract_hash(spec: Any) -> str:
    """Hash of the declared contract, handler excluded: any
    schema, capability rung, annotation, or declaration change
    moves it, which is exactly what makes a recorded proof
    stale."""
    return _spec_digest(normalize_spec(spec))


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"timestamp must be ISO text, got {value!r}")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_hash(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(
        r"[0-9a-f]{64}", value) is not None


def _entry_label_error(outcome: Any, proof_level: Any,
                       action: Any) -> str | None:
    """Outcome/proof/action must agree: a tool that did not run
    cannot carry fixture/live proof, and a contract sweep cannot
    claim an executed outcome. This stops inconsistent claims;
    it cannot stop a consistent forgery (unkeyed chain)."""
    if outcome not in SWEEP_OUTCOMES:
        return (f"outcome {outcome!r} is not one of "
                f"{SWEEP_OUTCOMES}")
    if action not in ("sweep", "sweep_run"):
        return f"action {action!r} is not sweep/sweep_run"
    if outcome in EXECUTED_OUTCOMES:
        if proof_level not in ("fixture", "live"):
            return (f"executed outcome {outcome!r} must carry "
                    "fixture/live proof, not "
                    f"{proof_level!r}")
        if action != "sweep_run":
            return (f"executed outcome {outcome!r} cannot ride "
                    f"action {action!r}")
    elif proof_level != "unknown":
        return (f"outcome {outcome!r} did not execute, so "
                f"proof_level must be unknown, not "
                f"{proof_level!r}")
    return None


class _LedgerReservation:
    """Slots held for one sweep; consumed one per append."""

    def __init__(self, count: int) -> None:
        self.remaining = count


class ProofLedger:
    """Append-only proof entries chained by an unkeyed hash.

    Each entry binds tool, contract hash, seed, proof level,
    outcome, recorded/retrieved timestamps, and receipt hash to
    the previous entry's hash. There is no update or delete;
    correction is a newer entry, and latest-per-tool reads the
    newest. Import is extend-only: the imported chain must
    contain the current chain as an exact prefix, so history
    cannot be rolled back, truncated, or swapped for a divergent
    chain. What this does NOT do is authenticate origin: the
    hash is unkeyed, so a wholly fabricated self-consistent
    chain imports into an empty ledger. Entries are recorded
    claims, never signed proof, and summaries say so.
    """

    def __init__(self, entries: Any = None) -> None:
        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = []
        self._reserved = 0
        if entries:
            verified = self._verify_entries(list(entries))
            if not verified["chain_valid"]:
                raise ValueError(
                    "ledger entries fail chain verification at "
                    f"index {verified['broken_at']}: "
                    f"{verified['reason']}")
            self._entries = [dict(e) for e in entries]

    @staticmethod
    def _entry_hash(body: dict[str, Any]) -> str:
        return _sha({k: v for k, v in body.items()
                     if k != "entry_hash"})

    @classmethod
    def _verify_entries(cls, entries: list) -> dict[str, Any]:
        if len(entries) > MAX_LEDGER_ENTRIES:
            return {"chain_valid": False, "broken_at": None,
                    "reason": f"{len(entries)} entries exceeds cap "
                              f"{MAX_LEDGER_ENTRIES}; refused, "
                              "never truncated"}
        previous = "genesis"
        for index, entry in enumerate(entries):
            def broken(reason: str) -> dict[str, Any]:
                return {"chain_valid": False, "broken_at": index,
                        "reason": reason}
            if not isinstance(entry, dict):
                return broken("entry is not an object")
            if entry.get("seq") != index:
                return broken(f"seq {entry.get('seq')!r} != {index}")
            if entry.get("previous_hash") != previous:
                return broken("previous_hash does not link to the "
                              "prior entry")
            if not str(entry.get("tool") or ""):
                return broken("tool is empty")
            if entry.get("proof_level") not in PROOF_LEVELS:
                return broken("proof_level "
                              f"{entry.get('proof_level')!r} unknown")
            label_error = _entry_label_error(
                entry.get("outcome"), entry.get("proof_level"),
                entry.get("action"))
            if label_error:
                return broken(label_error)
            if isinstance(entry.get("seed"), bool) or not isinstance(
                    entry.get("seed"), int):
                return broken("seed is not an integer")
            for field in ("contract_hash", "receipt_hash"):
                if not _is_hash(entry.get(field)):
                    return broken(f"{field} is not a sha256 hash")
            stamps = {}
            for field in ("recorded_at", "retrieved_at"):
                try:
                    stamps[field] = _parse_time(entry.get(field))
                except ValueError:
                    return broken(f"{field} is not an ISO timestamp")
            if stamps["retrieved_at"] < stamps["recorded_at"]:
                return broken("retrieved_at precedes recorded_at")
            horizon = datetime.now(timezone.utc).timestamp() \
                + MAX_CLOCK_SKEW_S
            if stamps["recorded_at"].timestamp() > horizon:
                return broken(
                    "recorded_at is in the future beyond clock "
                    f"skew ({MAX_CLOCK_SKEW_S}s); refused")
            if entry.get("entry_hash") != cls._entry_hash(entry):
                return broken("entry_hash mismatch; entry was "
                              "edited after recording")
            previous = entry["entry_hash"]
        return {"chain_valid": True, "broken_at": None,
                "reason": "", "head_hash": previous,
                "count": len(entries)}

    def capacity_remaining(self) -> int:
        with self._lock:
            return (MAX_LEDGER_ENTRIES - len(self._entries)
                    - self._reserved)

    @contextlib.contextmanager
    def reservation(self, count: int):
        """Hold ``count`` entry slots for one sweep.

        Refuses up front when the selection cannot fit, so the
        sweep never executes tools it cannot record; slots are
        consumed by appends carrying the token and released on
        exit, and direct appends cannot steal them meanwhile.
        """
        if isinstance(count, bool) or not isinstance(count, int) \
                or count < 0:
            raise ValueError(
                f"reservation count must be a non-negative "
                f"integer, got {count!r}")
        with self._lock:
            available = (MAX_LEDGER_ENTRIES - len(self._entries)
                         - self._reserved)
            if count > available:
                raise ValueError(
                    f"sweep selected {count} tools but the proof "
                    f"ledger has {available} of "
                    f"{MAX_LEDGER_ENTRIES} entries left; refused "
                    "before executing anything, never partially "
                    "recorded")
            self._reserved += count
        token = _LedgerReservation(count)
        try:
            yield token
        finally:
            with self._lock:
                self._reserved -= token.remaining
                token.remaining = 0

    def append(self, *, tool: str, contract_hash: str, seed: int,
               proof_level: str, outcome: str, receipt_hash: str,
               action: str = "sweep_run",
               recorded_at: str | None = None,
               retrieved_at: str | None = None,
               _reservation: Any = None) -> dict[str, Any]:
        if not str(tool or ""):
            raise ValueError("ledger tool must be named")
        if proof_level not in PROOF_LEVELS:
            raise ValueError(
                f"proof_level must be one of {PROOF_LEVELS}, "
                f"got {proof_level!r}; never relabeled on entry")
        label_error = _entry_label_error(outcome, proof_level,
                                         action)
        if label_error:
            raise ValueError(label_error)
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError(f"seed must be an integer, got {seed!r}")
        for field, value in (("contract_hash", contract_hash),
                             ("receipt_hash", receipt_hash)):
            if not _is_hash(value):
                raise ValueError(f"{field} must be a sha256 hash")
        stamp = recorded_at or _now()
        recorded = _parse_time(stamp)
        retrieved = retrieved_at or stamp
        if _parse_time(retrieved) < recorded:
            raise ValueError("retrieved_at precedes recorded_at")
        if recorded.timestamp() > datetime.now(
                timezone.utc).timestamp() + MAX_CLOCK_SKEW_S:
            raise ValueError(
                "recorded_at is in the future beyond clock skew "
                f"({MAX_CLOCK_SKEW_S}s); refused")
        with self._lock:
            if _reservation is not None:
                if _reservation.remaining <= 0:
                    raise ValueError(
                        "ledger reservation exhausted; append "
                        "refused, never truncated")
                if len(self._entries) >= MAX_LEDGER_ENTRIES:
                    raise ValueError(
                        f"ledger at cap {MAX_LEDGER_ENTRIES} "
                        "entries; append refused, never truncated")
                _reservation.remaining -= 1
                self._reserved -= 1
            elif len(self._entries) + self._reserved \
                    >= MAX_LEDGER_ENTRIES:
                raise ValueError(
                    f"ledger at cap {MAX_LEDGER_ENTRIES} entries "
                    f"({self._reserved} reserved); append "
                    "refused, never truncated")
            entry = {
                "seq": len(self._entries), "tool": str(tool),
                "contract_hash": contract_hash, "seed": seed,
                "proof_level": proof_level,
                "outcome": str(outcome), "action": str(action),
                "recorded_at": stamp, "retrieved_at": retrieved,
                "receipt_hash": receipt_hash,
                "previous_hash": (self._entries[-1]["entry_hash"]
                                  if self._entries else "genesis"),
            }
            entry["entry_hash"] = self._entry_hash(entry)
            self._entries.append(entry)
            return dict(entry)

    def entries(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._entries]

    def verify(self) -> dict[str, Any]:
        result = self._verify_entries(self.entries())
        return {"ok": True, **result, "authenticated": False,
                "integrity": LEDGER_INTEGRITY}

    def export(self) -> dict[str, Any]:
        entries = self.entries()
        return {"format": LEDGER_FORMAT, "count": len(entries),
                "head_hash": (entries[-1]["entry_hash"]
                              if entries else "genesis"),
                "authenticated": False,
                "integrity": LEDGER_INTEGRITY,
                "entries": entries}

    def export_json(self) -> str:
        return json.dumps(self.export(), sort_keys=True)

    @classmethod
    def from_export(cls, data: Any) -> "ProofLedger":
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError as exc:
                raise ValueError(
                    f"ledger import is not valid JSON: {exc}"
                ) from None
        if not isinstance(data, dict):
            raise ValueError("ledger import must be an export object")
        if data.get("authenticated") is True:
            raise ValueError(
                "ledger export claims authentication, but format "
                f"{LEDGER_FORMAT!r} is an unkeyed hash chain; "
                "mislabelled import refused")
        if data.get("format") != LEDGER_FORMAT:
            raise ValueError(
                f"ledger format {data.get('format')!r} != "
                f"{LEDGER_FORMAT!r}; refused")
        entries = data.get("entries")
        if not isinstance(entries, list):
            raise ValueError("ledger export has no entries list")
        if data.get("count") != len(entries):
            raise ValueError(
                f"ledger count {data.get('count')!r} != "
                f"{len(entries)} entries; tamper or truncation, "
                "refused")
        verified = cls._verify_entries(entries)
        if not verified["chain_valid"]:
            raise ValueError(
                "ledger chain broken at index "
                f"{verified['broken_at']}: {verified['reason']}; "
                "import refused")
        if data.get("head_hash") != verified["head_hash"]:
            raise ValueError(
                "ledger head_hash does not match the verified "
                "chain head; tamper or truncation, refused")
        return cls(entries)

    def load_export(self, data: Any) -> dict[str, Any]:
        """Extend this ledger with a verified export.

        Extend-only, never replace: the imported chain must
        contain the current chain as an exact prefix. A shorter
        import (rollback/truncation), a divergent chain, or an
        empty export over recorded history is refused with the
        ledger unchanged. Importing the identical chain is a
        no-op. Into an empty ledger any self-consistent chain
        is accepted as recorded claims — unauthenticated, as
        the summary states.
        """
        imported = ProofLedger.from_export(data).entries()
        with self._lock:
            if self._reserved:
                raise ValueError(
                    "ledger import refused while a sweep holds "
                    f"{self._reserved} reserved entries; retry "
                    "after it finishes")
            current = self._entries
            if len(imported) < len(current):
                raise ValueError(
                    f"ledger import of {len(imported)} entries "
                    f"would roll back {len(current)} recorded "
                    "entries; import is extend-only, refused, "
                    "ledger unchanged")
            for index, entry in enumerate(current):
                if imported[index] != entry:
                    raise ValueError(
                        "ledger import diverges from recorded "
                        f"history at index {index}; import is "
                        "extend-only, refused, ledger unchanged")
            added = len(imported) - len(current)
            self._entries = [dict(e) for e in imported]
        return {**self.summary(), "imported_added": added,
                "already_present": len(imported) - added}

    def latest_per_tool(self) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for entry in self.entries():
            latest[entry["tool"]] = entry
        return latest

    def summary(self) -> dict[str, Any]:
        entries = self.entries()
        by_proof = {level: 0 for level in PROOF_LEVELS}
        by_outcome: dict[str, int] = {}
        for entry in entries:
            by_proof[entry["proof_level"]] += 1
            by_outcome[entry["outcome"]] = (
                by_outcome.get(entry["outcome"], 0) + 1)
        verified = self._verify_entries(entries)
        return {
            "ok": True, "organ": "verification_fabric",
            "format": LEDGER_FORMAT,
            "entries": len(entries),
            "tools_covered": len({e["tool"] for e in entries}),
            "by_proof_level": by_proof,
            "by_outcome": dict(sorted(by_outcome.items())),
            "head_hash": (entries[-1]["entry_hash"]
                          if entries else "genesis"),
            "chain_valid": verified["chain_valid"],
            "first_recorded_at": (entries[0]["recorded_at"]
                                  if entries else None),
            "last_recorded_at": (entries[-1]["recorded_at"]
                                 if entries else None),
            "append_only": True,
            "authenticated": False,
            "integrity": LEDGER_INTEGRITY,
            "import_rule": "extend-only: an import must contain "
                           "the current chain as an exact "
                           "prefix; rollback and divergent "
                           "chains are refused",
            "reserved_entries": self._reserved,
            "capacity_remaining": (
                MAX_LEDGER_ENTRIES - len(entries)
                - self._reserved),
        }

    def stale(self, specs: Any, *, max_age_s: int = 604_800,
              now: str | None = None) -> dict[str, Any]:
        """Latest proof per tool vs the current registry. Fresh
        requires ALL of: latest outcome ``passed``, proof level
        fixture/live (``unknown`` is not proof), current contract
        hash, and a non-future timestamp inside the caller's age
        bound. Anything else is stale by named reason — a fresh
        contract-only/findings/deadline row is debt, not proof.
        Tools with no proof and ledger tools gone from the
        registry are named separately, never folded into stale."""
        max_age_s = _bounded_int(max_age_s, "max_age_s", 0,
                                 MAX_PROOF_AGE_S)
        moment = _parse_time(now) if now else datetime.now(
            timezone.utc)
        if isinstance(specs, dict):
            spec_list = list(specs.values())
        else:
            spec_list = list(specs or [])
        current = {}
        for spec in spec_list:
            normalized = normalize_spec(spec)
            current[normalized["name"]] = contract_hash(normalized)
        latest = self.latest_per_tool()
        stale_rows, fresh_rows = [], []
        for tool in sorted(latest):
            entry = latest[tool]
            if tool not in current:
                continue
            reasons = []
            if entry["contract_hash"] != current[tool]:
                reasons.append("contract_hash_changed")
            if entry["outcome"] != "passed":
                reasons.append("outcome_not_passed")
            if entry["proof_level"] not in ("fixture", "live"):
                reasons.append("proof_level_unknown")
            age_s = int((moment
                         - _parse_time(entry["recorded_at"])
                         ).total_seconds())
            if age_s < 0:
                reasons.append("recorded_in_future")
            elif age_s > max_age_s:
                reasons.append("age_exceeded")
            row = {"tool": tool, "seq": entry["seq"],
                   "proof_level": entry["proof_level"],
                   "outcome": entry["outcome"],
                   "recorded_at": entry["recorded_at"],
                   "age_s": age_s, "reasons": reasons,
                   "ledger_contract_hash": entry["contract_hash"],
                   "current_contract_hash": current[tool],
                   "entry_hash": entry["entry_hash"]}
            (stale_rows if reasons else fresh_rows).append(row)
        return {
            "ok": True, "organ": "verification_fabric",
            "max_age_s": max_age_s,
            "checked_at": moment.isoformat(),
            "stale": stale_rows, "fresh": fresh_rows,
            "no_proof": sorted(set(current) - set(latest)),
            "tool_missing": sorted(set(latest) - set(current)),
            "summary": {
                "stale": len(stale_rows), "fresh": len(fresh_rows),
                "no_proof": len(set(current) - set(latest)),
                "tool_missing": len(set(latest) - set(current)),
                "contract_hash_changed": sum(
                    1 for r in stale_rows
                    if "contract_hash_changed" in r["reasons"]),
                "age_exceeded": sum(
                    1 for r in stale_rows
                    if "age_exceeded" in r["reasons"]),
                "outcome_not_passed": sum(
                    1 for r in stale_rows
                    if "outcome_not_passed" in r["reasons"]),
                "proof_level_unknown": sum(
                    1 for r in stale_rows
                    if "proof_level_unknown" in r["reasons"]),
                "recorded_in_future": sum(
                    1 for r in stale_rows
                    if "recorded_in_future" in r["reasons"]),
            },
        }


# ------------------------------------------------------------------
# Stale-proof paydown: plan debt, execute a bounded batch, recount
# ------------------------------------------------------------------

MAX_PAYDOWN_BATCH = 256
_PAYDOWN_REASON_RANK = {
    "contract_hash_changed": 0,
    "outcome_not_passed": 1,
    "proof_level_unknown": 1,
    "recorded_in_future": 1,
    "no_proof": 2,
    "age_exceeded": 3,
}


def _paydown_specs(specs: Any) -> dict[str, dict[str, Any]]:
    if isinstance(specs, dict):
        spec_list = list(specs.values())
    else:
        spec_list = list(specs or [])
    by_name: dict[str, dict[str, Any]] = {}
    for spec in spec_list:
        normalized = normalize_spec(spec)
        if normalized["name"] in by_name:
            raise ValueError(
                f"duplicate tool name {normalized['name']!r} in "
                "paydown input; refused")
        by_name[normalized["name"]] = normalized
    return by_name


def proof_paydown_plan(specs: Any, ledger: ProofLedger, *,
                       max_age_s: int = 604_800,
                       cap: int = 64, offset: int = 0,
                       count: int = 4, seed: int = 1,
                       now: str | None = None,
                       live_registry: Any = None,
                       known_capabilities: Any = None,
                       ) -> dict[str, Any]:
    """Deterministic stale/no-proof debt queue.

    Debt is every tool whose latest ledger entry is not a fresh
    proof: outcome not ``passed``, proof level ``unknown``,
    contract hash moved, timestamp future-dated or aged out — or
    with no entry at all. Ordering is severity-first (contract
    changed, then non-passing/unproven/future, then no proof,
    then age-only), oldest proof first inside a class, then tool
    name. ``cap``/``offset`` page the queue and truncation is
    named; an offset past the debt total refuses instead of
    returning a silently empty page. Planning executes nothing
    and appends nothing. Eligibility/blockers are computed per
    tool so an operator can see which debt this organ can
    actually pay down and which needs a different proof route.
    ``plan_hash`` binds the selected rows with their reasons,
    ledger seq/entry hashes, the ledger head, seed, offset, cap,
    count, and age bound, so a run can demand the exact plan it
    reviewed via ``expected_plan_hash``.
    """
    cap = _bounded_int(cap, "cap", 1, MAX_PAYDOWN_BATCH)
    offset = _bounded_int(offset, "offset", 0, MAX_SWEEP_TOOLS)
    count = _bounded_int(count, "count", 1, MAX_CASES)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}")
    by_name = _paydown_specs(specs)
    stale = ledger.stale(list(by_name.values()),
                         max_age_s=max_age_s, now=now)
    rows: list[dict[str, Any]] = []
    for row in stale["stale"]:
        reasons = list(row["reasons"])
        primary = min(reasons, key=lambda r: _PAYDOWN_REASON_RANK[r])
        rows.append({**row, "primary_reason": primary,
                     "debt_kind": "stale"})
    for tool in stale["no_proof"]:
        rows.append({
            "tool": tool, "seq": None, "proof_level": "unknown",
            "outcome": "no_proof", "recorded_at": None,
            "age_s": None, "reasons": ["no_proof"],
            "primary_reason": "no_proof", "debt_kind": "no_proof",
            "ledger_contract_hash": None,
            "current_contract_hash": contract_hash(by_name[tool]),
            "entry_hash": None,
        })
    if offset > len(rows):
        raise ValueError(
            f"offset {offset} exceeds debt_total {len(rows)}; "
            "refused, never a silently empty page that reads "
            "as no debt")
    live = live_registry is not None
    for row in rows:
        spec = by_name[row["tool"]]
        contract = contract_check(
            spec, known_capabilities=known_capabilities)
        safety = contract["safety"]
        if live:
            # Live paydown may execute only allowlisted /
            # author-opted-in tools, through registry dispatch;
            # a merely safe live tool is external-proof debt.
            blockers = list(safety["live_blockers"])
            eligible = bool(safety["live_execution_allowed"])
        else:
            blockers = list(safety["blockers"])
            eligible = bool(safety["safe_to_execute"]
                            and callable(spec["fn"]))
            if safety["safe_to_execute"] \
                    and not callable(spec["fn"]):
                blockers.append("no callable handler to execute")
        if not contract["contract_clean"]:
            blockers.append("contract findings: " + ",".join(
                f["code"] for f in contract["findings"]))
        row["eligible_to_execute"] = bool(
            eligible and contract["contract_clean"])
        row["blockers"] = blockers
        row["estimated_cases"] = count if row[
            "eligible_to_execute"] else 0
        row["paydown_route"] = (
            "execute" if row["eligible_to_execute"]
            else "external_proof_required")
    rows.sort(key=lambda r: (
        _PAYDOWN_REASON_RANK[r["primary_reason"]],
        -(r["age_s"] or 0), r["tool"]))
    selected = rows[offset:offset + cap]
    truncated = max(0, len(rows) - offset - len(selected))
    entries = ledger.entries()
    ledger_head = (entries[-1]["entry_hash"]
                   if entries else "genesis")
    fresh_tools = sorted(r["tool"] for r in stale["fresh"])
    return {
        "ok": True, "organ": "verification_fabric",
        "action": "ledger_paydown_plan",
        "max_age_s": max_age_s, "checked_at": stale["checked_at"],
        "seed": seed, "count": count,
        "debt_total": len(rows),
        "debt_tools": [r["tool"] for r in rows],
        "debt_by_primary_reason": {
            reason: sum(1 for r in rows
                        if r["primary_reason"] == reason)
            for reason in sorted({r["primary_reason"]
                                  for r in rows})},
        "offset": offset, "cap": cap,
        "selected": len(selected), "truncated": truncated,
        "next_offset": offset + len(selected) if truncated else None,
        "eligible_in_batch": sum(
            1 for r in selected if r["eligible_to_execute"]),
        "external_proof_in_batch": sum(
            1 for r in selected if not r["eligible_to_execute"]),
        "estimated_cases": sum(r["estimated_cases"]
                               for r in selected),
        "tool_missing": stale["tool_missing"],
        "fresh": len(fresh_tools),
        "fresh_passed": len(fresh_tools),
        "fresh_tools": fresh_tools,
        "ledger_entries": len(entries),
        "ledger_head_hash": ledger_head,
        "batch": selected,
        "plan_hash": _sha({
            "version": 2,
            "mode": "live" if live else "fixture",
            "rows": [{
                "tool": r["tool"], "reasons": r["reasons"],
                "primary_reason": r["primary_reason"],
                "outcome": r["outcome"],
                "proof_level": r["proof_level"],
                "seq": r["seq"], "entry_hash": r["entry_hash"],
                "recorded_at": r["recorded_at"],
                "ledger_contract_hash":
                    r["ledger_contract_hash"],
                "current_contract_hash":
                    r["current_contract_hash"],
                "eligible_to_execute": r["eligible_to_execute"],
                "blockers": r["blockers"],
            } for r in selected],
            "debt_total": len(rows), "offset": offset,
            "cap": cap, "count": count, "seed": seed,
            "max_age_s": max_age_s,
            "ledger_entries": len(entries),
            "ledger_head_hash": ledger_head,
            "fresh_tools": fresh_tools,
            "tool_missing": stale["tool_missing"]}),
        "honesty": "plan only: nothing executed, nothing "
                   "appended; debt is latest-not-passed, "
                   "unproven, contract-changed, future-dated, "
                   "aged, or absent proof; ineligible debt "
                   "needs an external proof route and is "
                   "never counted paid",
    }


def proof_paydown_run(specs: Any, ledger: ProofLedger, *,
                      max_age_s: int = 604_800, cap: int = 64,
                      offset: int = 0, seed: int = 1,
                      count: int = 4, deadline_s: int = 5,
                      sweep_deadline_s: int = 60,
                      expected_plan_hash: str | None = None,
                      now: str | None = None,
                      live_registry: Any = None,
                      known_capabilities: Any = None,
                      ) -> dict[str, Any]:
    """Execute one planned paydown batch and recount debt.

    Only an executed ``passed`` sweep row bound to the current
    contract hash counts as paid down. Findings, contract-only,
    contract-findings, and deadline-skipped rows append their
    honest ledger entry and remain debt by name on the recount
    and on any immediate replan — a fresh timestamp alone never
    erases debt. When ``expected_plan_hash`` is supplied it must
    match the freshly computed plan or the run refuses before
    executing or appending anything. Ledger capacity for the
    whole batch is pre-checked before any tool executes; a
    mid-batch failure names the partial entries appended.
    """
    by_name = _paydown_specs(specs)
    plan = proof_paydown_plan(
        list(by_name.values()), ledger, max_age_s=max_age_s,
        cap=cap, offset=offset, count=count, seed=seed, now=now,
        live_registry=live_registry,
        known_capabilities=known_capabilities)
    if expected_plan_hash is not None and \
            expected_plan_hash != plan["plan_hash"]:
        raise ValueError(
            "expected_plan_hash "
            f"{expected_plan_hash!r} != current plan_hash "
            f"{plan['plan_hash']!r}; the reviewed plan is stale, "
            "refused before executing or appending anything")
    names = [row["tool"] for row in plan["batch"]]
    entries_before = len(ledger.entries())
    if not names:
        return {
            "ok": True, "organ": "verification_fabric",
            "action": "ledger_paydown_run",
            "plan_hash": plan["plan_hash"],
            "expected_plan_hash": expected_plan_hash,
            "debt_before": plan["debt_total"],
            "debt_after": plan["debt_total"],
            "batch_tools": [], "executed_batch": 0,
            "paid_down": [], "paid_down_count": 0,
            "remaining_debt": [], "remaining_in_batch": 0,
            "remaining_debt_total": plan["debt_total"],
            "debt_beyond_batch": plan["debt_tools"],
            "ledger_entries_before": entries_before,
            "ledger_entries_after": entries_before,
            "tool_missing": plan["tool_missing"],
            "sweep": None,
            "honesty": ("no debt at all; nothing executed or "
                        "appended" if not plan["debt_total"] else
                        "batch is empty at this offset but "
                        f"{plan['debt_total']} debt tool(s) "
                        "remain named in debt_beyond_batch; "
                        "nothing executed or appended"),
        }
    available = (ledger.capacity_remaining()
                 if hasattr(ledger, "capacity_remaining")
                 else MAX_LEDGER_ENTRIES - entries_before)
    if len(names) > available:
        raise ValueError(
            f"ledger capacity pre-check: batch of {len(names)} "
            f"needs {len(names)} entries but only {available} "
            f"of {MAX_LEDGER_ENTRIES} remain "
            f"({entries_before} recorded); refused before "
            "executing or appending anything, never a partial "
            "batch")
    try:
        sweep = sweep_registry(
            list(by_name.values()), seed=seed, count=count,
            deadline_s=deadline_s,
            sweep_deadline_s=sweep_deadline_s,
            cap=len(names), names=names, execute=True,
            ledger=ledger, now=now,
            live_registry=live_registry,
            known_capabilities=known_capabilities)
    except ValueError as exc:
        partial = ledger.entries()[entries_before:]
        raise ValueError(
            "paydown sweep failed mid-batch; partial ledger "
            f"entries appended: {len(partial)} "
            f"(seq {[e['seq'] for e in partial]}, tools "
            f"{[e['tool'] for e in partial]}); unpaid debt is "
            f"unchanged by those rows; cause: {exc}") from None
    current = {name: contract_hash(spec)
               for name, spec in by_name.items()}
    paid, remaining = [], []
    for row in sweep["rows"]:
        entry = {
            "tool": row["tool"], "outcome": row["outcome"],
            "executed": row["executed"],
            "proof_level": row["proof_level"],
            "contract_hash": row["contract_hash"],
            "ledger_seq": row.get("ledger_seq"),
            "blockers": row.get("blockers", []),
            "findings": row.get("run_findings", row["findings"]),
        }
        if row["executed"] and row["outcome"] == "passed" \
                and row["contract_hash"] == current[row["tool"]]:
            paid.append(entry)
        else:
            entry["remaining_reason"] = (
                "not_executed" if not row["executed"] else
                "executed_not_passed")
            remaining.append(entry)
    after = proof_paydown_plan(
        list(by_name.values()), ledger, max_age_s=max_age_s,
        cap=MAX_PAYDOWN_BATCH, offset=0, count=count, seed=seed,
        now=now, live_registry=live_registry,
        known_capabilities=known_capabilities)
    return {
        "ok": True, "organ": "verification_fabric",
        "action": "ledger_paydown_run",
        "plan_hash": plan["plan_hash"],
        "expected_plan_hash": expected_plan_hash,
        "debt_before": plan["debt_total"],
        "debt_after": after["debt_total"],
        "batch_tools": names,
        "executed_batch": sweep["executed"],
        "paid_down": paid, "remaining_debt": remaining,
        "paid_down_count": len(paid),
        "remaining_in_batch": len(remaining),
        "remaining_debt_total": after["debt_total"],
        "debt_beyond_batch": [
            tool for tool in after["debt_tools"]
            if tool not in set(names)],
        "fresh_passed_after": after["fresh_passed"],
        "ledger_entries_before": entries_before,
        "ledger_entries_after": len(ledger.entries()),
        "tool_missing": after["tool_missing"],
        "sweep": sweep,
        "honesty": "paid_down requires executed+passed+current "
                   "contract hash; a fresh ledger timestamp, "
                   "contract-only row, or findings row remains "
                   "debt on the recount and on replan. Proof "
                   "provenance is derived by the sweep "
                   "(fixture for injected specs, live only "
                   "for registry dispatch), never upgraded; "
                   "ledger entries are unauthenticated "
                   "recorded claims",
    }


_LEDGER = ProofLedger()


def default_ledger() -> ProofLedger:
    """Process-wide ledger the endpoint/tool surface records to."""
    return _LEDGER

_PLAIN_NEGATION = re.compile(
    r"\b(do not|don't|dont|never|without|plan only|only plan|"
    r"just plan|dry run|preview only|no execution|"
    r"cannot|can not|cant|wont|shouldnt|mustnt|[a-z]+n't|"
    r"no\s+(?:run|running|execute|executing|execution)|"
    r"not\s+(?:to\s+)?(?:run|running|execute|executing))\b")


def _normalize_plain(text: str) -> str:
    """Normalize plain words before any keyword matching.

    Chat autocorrect writes curly apostrophes and people
    hyphenate negations: without this, ``don’t run``,
    ``no-run`` and ``do-not-run`` slipped past the negation
    guard while ``\\brun\\b`` still matched, so a negated
    instruction executed. Curly/modifier apostrophes become
    ASCII and hyphens/dashes become spaces, so those forms
    negate exactly like their spaced ASCII spellings.
    Underscores survive: tool names (``paydown_helper``)
    are not keywords.
    """
    cleaned = str(text or "").strip().lower()
    for mark in ("’", "‘", "ʼ", "`", "´"):
        cleaned = cleaned.replace(mark, "'")
    cleaned = re.sub(r"[-\u2010-\u2015\u2212]+", " ", cleaned)
    return " ".join(cleaned.split())


def _plain_execute(cleaned: str) -> bool:
    """Affirmative execute verb only. Negation/plan-only wins
    over any run/execute word, and ``live`` alone never
    executes — it names a proof level, not an instruction.
    ``cleaned`` must already be ``_normalize_plain`` output."""
    if _PLAIN_NEGATION.search(cleaned):
        return False
    return bool(re.search(r"\b(run|execute|executing)\b",
                          cleaned))


def parse_plain(text: str) -> dict[str, Any] | None:
    cleaned = _normalize_plain(text)
    if not cleaned:
        return None
    if cleaned in ("verification fabric status", "proof status",
                   "verify status"):
        return {"action": "status"}
    seed_match = re.search(r"seed\s+(\d+)", cleaned)
    seed = int(seed_match.group(1)) if seed_match else 1
    # An explicit tool request wins over every keyword below:
    # 'verify tool paydown_helper' verifies that tool, it does
    # not plan a paydown. Word boundaries below also keep
    # paydown_helper/sweep_tool from matching as keywords.
    explicit = re.match(
        r"(verify|fuzz|contract(?: check)?|mutate|test)\s+"
        r"tool\s+([a-z0-9_]+)", cleaned)
    if explicit:
        verb, tool = explicit.group(1), explicit.group(2)
        action = {"verify": "run", "test": "run", "fuzz": "fuzz",
                  "mutate": "mutate"}.get(verb, "contract")
        return {"action": action, "tool": tool, "seed": seed}
    if re.search(r"\bpay\s+down\b|\bpaydown\b", cleaned):
        cap_match = re.search(r"cap\s+(\d+)", cleaned)
        parsed = {"action": "ledger_paydown_run"
                  if _plain_execute(cleaned)
                  else "ledger_paydown_plan", "seed": seed}
        if cap_match:
            parsed["cap"] = int(cap_match.group(1))
        return parsed
    if re.search(r"\blive\b", cleaned) \
            and re.search(r"\bsweep\b", cleaned):
        # "live" names the registry, not execution: only an
        # affirmative run/execute verb executes, and negation
        # or plan-only wording wins over it.
        parsed_live: dict[str, Any] = {
            "action": "live_sweep_run"
            if _plain_execute(cleaned) else "live_sweep",
            "seed": seed}
        cap_match = re.search(r"cap\s+(\d+)", cleaned)
        if cap_match:
            parsed_live["cap"] = int(cap_match.group(1))
        offset_match = re.search(r"offset\s+(\d+)", cleaned)
        if offset_match:
            parsed_live["offset"] = int(offset_match.group(1))
        return parsed_live
    if re.search(r"\bsweep\b", cleaned):
        execute = _plain_execute(cleaned)
        cap_match = re.search(r"cap\s+(\d+)", cleaned)
        parsed: dict[str, Any] = {
            "action": "sweep_run" if execute else "sweep",
            "seed": seed}
        if cap_match:
            parsed["cap"] = int(cap_match.group(1))
        return parsed
    if "proof ledger" in cleaned or "ledger" in cleaned:
        if "export" in cleaned:
            return {"action": "ledger_export"}
        if "latest" in cleaned:
            return {"action": "ledger_latest"}
        return {"action": "ledger_summary"}
    if "stale" in cleaned:
        age = re.search(
            r"(\d+)\s*(seconds?|secs?|s|minutes?|mins?|m|"
            r"hours?|hrs?|h|days?|d)\b", cleaned)
        parsed = {"action": "ledger_stale"}
        if age:
            unit = age.group(2)
            factor = (1 if unit.startswith("s") else
                      60 if unit.startswith("m") else
                      3600 if unit.startswith("h") else 86400)
            parsed["max_age_s"] = int(age.group(1)) * factor
        return parsed
    if cleaned in ("latest proofs", "latest proof per tool"):
        return {"action": "ledger_latest"}
    match = re.search(
        r"\b(verify|fuzz|contract(?: check)?|mutate|test)\s+"
        r"(?:tool\s+)?([a-z0-9_]+)", cleaned)
    if match:
        verb, tool = match.group(1), match.group(2)
        action = {"verify": "run", "test": "run", "fuzz": "fuzz",
                  "mutate": "mutate"}.get(verb, "contract")
        seed_match = re.search(r"seed\s+(\d+)", cleaned)
        return {"action": action, "tool": tool,
                "seed": int(seed_match.group(1))
                if seed_match else 1}
    return None


READ_ACTIONS = ("status", "contract", "generate", "mutate",
                "sweep", "live_sweep", "ledger_summary",
                "ledger_latest", "ledger_stale", "ledger_export",
                "ledger_paydown_plan")
EXECUTE_ACTIONS = ("run", "fuzz", "sweep_run", "live_sweep_run",
                   "ledger_import", "ledger_paydown_run")
ACTIONS = READ_ACTIONS + EXECUTE_ACTIONS + ("ask",)
EXECUTING_ACTIONS = frozenset(EXECUTE_ACTIONS)


def resolve_action(action: str = "status", text: str = "",
                   tool: str = "", seed: int = 1,
                   ) -> dict[str, Any]:
    """Resolve the effective action before any method gate.

    Plain words may not silently override an explicit conflicting
    action; ``ask`` requires plain words and dispatches them.
    """
    normalized = str(action or "status").strip().lower() \
        .replace("-", "_")
    if normalized not in ACTIONS:
        return _err(f"unknown action {action!r}")
    if text and str(text).strip():
        parsed = parse_plain(text)
        if parsed is None:
            return _err(
                "could not parse plain words; try 'verify tool "
                "<name> seed 7', 'fuzz <name>', 'contract check "
                "<name>', 'sweep registry proofs', 'live "
                "registry proof sweep', 'run live registry "
                "proof sweep cap 32', 'proof ledger summary', "
                "'stale proofs', or 'proof status'")
        if normalized not in ("ask", "status") \
                and parsed["action"] != normalized:
            return _err(
                f"action {normalized!r} conflicts with plain "
                f"words resolving to {parsed['action']!r}; "
                "send one or the other")
        resolved = {"ok": True, "action": parsed["action"],
                    "tool": parsed.get("tool", tool),
                    "seed": parsed.get("seed", seed)}
        for key in ("cap", "max_age_s", "offset"):
            if key in parsed:
                resolved[key] = parsed[key]
        return resolved
    if normalized == "ask":
        return _err(
            "action 'ask' requires plain words in text, e.g. "
            "text='verify tool <name> seed 7'")
    return {"ok": True, "action": normalized, "tool": tool,
            "seed": seed}


def method_gate(method: str, action: str = "status",
                text: str = "") -> dict[str, Any]:
    """GET never executes and never carries plain words.

    Returns the resolved action dict, or an error dict with
    ``http_status`` for the endpoint layer.
    """
    if str(method or "").strip().upper() != "POST":
        if text and str(text).strip():
            return {**_err(
                "plain words (text) are POST-only; GET carries "
                "no executing verbs", "method_not_allowed"),
                "http_status": 405}
        normalized = str(action or "status").strip().lower() \
            .replace("-", "_")
        if normalized in EXECUTING_ACTIONS:
            return {**_err(
                f"action {normalized!r} executes tools; "
                "POST only", "method_not_allowed"),
                "http_status": 405}
    resolved = resolve_action(action, text)
    if not resolved.get("ok"):
        return {**resolved, "http_status": 400}
    return resolved


def verification_fabric(action: str = "status", *, tool: str = "",
                        text: str = "", seed: int = 1,
                        count: int = 8, deadline_s: int = 5,
                        total_budget_s: int = DEFAULT_TOTAL_BUDGET_S,
                        spec: Any = None,
                        fn: Callable[..., Any] | None = None,
                        cap: int | None = None, offset: int = 0,
                        expected_plan_hash: str | None = None,
                        sweep_deadline_s: int = 60,
                        max_age_s: int = 604_800,
                        specs: Any = None, names: Any = None,
                        ledger: Any = None,
                        ledger_data: Any = None,
                        append_ledger: bool = True,
                        now: str | None = None,
                        ) -> dict[str, Any]:
    """Verification fabric surface.

    No proof_level parameter exists: provenance is derived from
    how the tool was resolved and executed. An injected spec/fn
    is fixture proof; a named live tool executed through registry
    dispatch is live proof; everything else is unknown.
    """
    try:
        resolved = resolve_action(action, text, tool, seed)
        if not resolved.get("ok"):
            return resolved
        action = resolved["action"]
        tool = resolved.get("tool", tool)
        seed = resolved.get("seed", seed)
        cap = resolved.get("cap", cap)
        offset = resolved.get("offset", offset)
        max_age_s = resolved.get("max_age_s", max_age_s)
        if action == "status":
            return {
                "ok": True, "organ": "verification_fabric",
                "actions": list(ACTIONS),
                "read_actions": list(READ_ACTIONS),
                "execute_actions_post_only":
                    list(EXECUTE_ACTIONS),
                "ledger": (ledger or _LEDGER).summary(),
                "proof_levels": list(PROOF_LEVELS),
                "proof_provenance": (
                    "derived internally: fixture for injected "
                    "spec/runner, live only for registry-"
                    "dispatched execution, unknown otherwise; "
                    "never caller-supplied"),
                "read_capabilities": sorted(READ_CAPABILITIES),
                "execution_allowlist": sorted(EXECUTION_ALLOWLIST),
                "live_execution": (
                    "allowlist or author opt-in "
                    "metadata['verification']['execute']=True, "
                    "through ToolRegistry.call with an explicit "
                    "read grant; raw fn never called"),
                "bounds": {
                    "max_cases": MAX_CASES,
                    "max_deadline_s": MAX_DEADLINE_S,
                    "max_total_budget_s": MAX_TOTAL_BUDGET_S,
                    "default_total_budget_s":
                        DEFAULT_TOTAL_BUDGET_S,
                    "max_result_bytes": MAX_RESULT_BYTES,
                    "max_sweep_tools": MAX_SWEEP_TOOLS,
                    "max_sweep_deadline_s":
                        MAX_SWEEP_DEADLINE_S,
                    "max_ledger_entries": MAX_LEDGER_ENTRIES,
                    "max_paydown_batch": MAX_PAYDOWN_BATCH,
                    "default_live_sweep_cap":
                        DEFAULT_LIVE_SWEEP_CAP},
                "registry_cached": "registry" in _REGISTRY_CACHE,
                "honesty": (
                    "unsafe/unallowlisted tools contract-only, "
                    "proof unknown; fixture proof never "
                    "relabeled live; receipts internally "
                    "consistent, tamper-detecting only against "
                    "an anchored chain head; ledger entries are "
                    "unauthenticated recorded claims (unkeyed "
                    "hash chain), import extend-only"),
            }
        if action in ("live_sweep", "live_sweep_run"):
            if specs is not None or spec is not None:
                return _err(
                    "live sweep resolves the live registry "
                    "itself; injected specs are fixture proof — "
                    "use sweep/sweep_run for them, never "
                    "relabeled live")
            book = ledger if ledger is not None else _LEDGER
            execute_live = action == "live_sweep_run"
            # Absent cap defaults to the bounded live batch;
            # an explicit cap is refused above MAX_SWEEP_TOOLS,
            # never clamped.
            return live_registry_sweep(
                execute=execute_live, seed=seed, count=count,
                deadline_s=deadline_s,
                sweep_deadline_s=sweep_deadline_s,
                cap=(DEFAULT_LIVE_SWEEP_CAP if cap is None
                     else cap),
                offset=offset, names=names, ledger=book,
                append_ledger=bool(append_ledger)
                and execute_live, now=now)
        if action in ("sweep", "sweep_run", "ledger_summary",
                      "ledger_latest", "ledger_stale",
                      "ledger_export", "ledger_import",
                      "ledger_paydown_plan",
                      "ledger_paydown_run"):
            book = ledger if ledger is not None else _LEDGER
            if action == "ledger_summary":
                return book.summary()
            if action == "ledger_latest":
                latest = book.latest_per_tool()
                return {"ok": True, "organ": "verification_fabric",
                        "tools": sorted(latest),
                        "latest": {name: latest[name]
                                   for name in sorted(latest)},
                        "count": len(latest),
                        "authenticated": False,
                        "integrity": LEDGER_INTEGRITY}
            if action == "ledger_export":
                return {"ok": True, "organ": "verification_fabric",
                        "ledger": book.export()}
            if action == "ledger_import":
                if ledger_data is None:
                    return _err(
                        "ledger_import needs the exported ledger "
                        "object; nothing imported")
                return {"ok": True, "organ": "verification_fabric",
                        "imported": book.load_export(ledger_data)}
            # cap=None means "not supplied": paydown defaults
            # to a 64 batch, sweep to MAX_SWEEP_TOOLS. An
            # explicit cap is never reinterpreted — cap=2048
            # on paydown refuses above MAX_PAYDOWN_BATCH
            # instead of silently clamping to 64.
            execute = action == "sweep_run"
            if specs is not None:
                if action == "ledger_stale":
                    return book.stale(specs, max_age_s=max_age_s,
                                      now=now)
                if action == "ledger_paydown_plan":
                    return proof_paydown_plan(
                        specs, book, max_age_s=max_age_s,
                        cap=64 if cap is None else cap,
                        offset=offset, count=count, seed=seed,
                        now=now)
                if action == "ledger_paydown_run":
                    return proof_paydown_run(
                        specs, book, max_age_s=max_age_s,
                        cap=64 if cap is None else cap,
                        offset=offset, seed=seed,
                        count=count, deadline_s=deadline_s,
                        sweep_deadline_s=sweep_deadline_s,
                        expected_plan_hash=expected_plan_hash,
                        now=now)
                return sweep_registry(
                    specs, seed=seed, count=count,
                    deadline_s=deadline_s,
                    sweep_deadline_s=sweep_deadline_s,
                    cap=MAX_SWEEP_TOOLS if cap is None else cap,
                    offset=offset, names=names, execute=execute,
                    # A contract sweep is a read: it records
                    # nothing. An executing sweep appends one
                    # ledger entry per selected tool.
                    ledger=book if execute else None, now=now)
            registry = _live_registry()
            live_specs = list(registry._tools.values())
            known = getattr(
                registry, "_capability_extensions", set())
            if action == "ledger_stale":
                return book.stale(live_specs,
                                  max_age_s=max_age_s, now=now)
            if action == "ledger_paydown_plan":
                return proof_paydown_plan(
                    live_specs, book, max_age_s=max_age_s,
                    cap=64 if cap is None else cap,
                    offset=offset, count=count, seed=seed,
                    now=now, live_registry=registry,
                    known_capabilities=known)
            if action == "ledger_paydown_run":
                return proof_paydown_run(
                    live_specs, book, max_age_s=max_age_s,
                    cap=64 if cap is None else cap,
                    offset=offset, seed=seed,
                    count=count, deadline_s=deadline_s,
                    sweep_deadline_s=sweep_deadline_s,
                    expected_plan_hash=expected_plan_hash,
                    now=now, live_registry=registry,
                    known_capabilities=known)
            return sweep_registry(
                live_specs, seed=seed, count=count,
                deadline_s=deadline_s,
                sweep_deadline_s=sweep_deadline_s,
                cap=MAX_SWEEP_TOOLS if cap is None else cap,
                offset=offset, names=names, execute=execute,
                ledger=book if execute else None, now=now,
                live_registry=registry,
                known_capabilities=known)
        count, deadline_s, total_budget_s = _validate_bounds(
            count, deadline_s, total_budget_s)
        if spec is not None or fn is not None:
            if spec is None:
                return _err("an injected fn requires its spec; "
                            "proof would be unbound")
            s = normalize_spec(spec)
            if action == "contract":
                return contract_check(s)
            if action == "generate":
                return generate_cases(s, seed=seed, count=count)
            if action == "mutate":
                return mutate_contracts(s)
            if action == "run":
                return run_cases(
                    s, fn, seed=seed, count=count,
                    deadline_s=deadline_s,
                    total_budget_s=total_budget_s)
            if action == "fuzz":
                return fuzz_tool(
                    s, fn, seed=seed, count=count,
                    deadline_s=deadline_s,
                    total_budget_s=total_budget_s)
            return _err(f"unknown action {action!r}")
        if not tool:
            return _err("tool name is required")
        if tool in SELF_NAMES:
            return {"ok": False,
                    "error_kind": "unsafe_to_execute",
                    "error": "verify_fabric never executes "
                             "itself (recursion)",
                    "tool": tool, "proof_level": "unknown",
                    "passed": False,
                    "organ": "verification_fabric"}
        registry = _live_registry()
        live_spec = registry._tools.get(tool)
        if live_spec is None:
            return _err(f"no registered tool named {tool!r}",
                        "unknown_tool")
        s = normalize_spec(live_spec)
        known = getattr(registry, "_capability_extensions", set())
        if action == "contract":
            return contract_check(s, known_capabilities=known)
        if action == "generate":
            return generate_cases(s, seed=seed, count=count)
        if action == "mutate":
            return mutate_contracts(s)
        safety = safety_class(s)
        if not safety["live_execution_allowed"]:
            return {"ok": False,
                    "error_kind": "unsafe_to_execute",
                    "error": "live execution refused: "
                             + "; ".join(safety["live_blockers"]),
                    "tool": tool, "safety": safety,
                    "proof_level": "unknown", "passed": False,
                    "organ": "verification_fabric"}
        runner = _live_runner(registry, s)
        implementation = _implementation_identity(live_spec.fn, s)
        implementation["dispatch"] = "ToolRegistry.call"
        implementation["registry_tools"] = len(registry._tools)
        if action == "run":
            return _execute_run(
                s, runner, "live", seed=seed, count=count,
                deadline_s=deadline_s,
                total_budget_s=total_budget_s,
                implementation=implementation)
        if action == "fuzz":
            return _execute_fuzz(
                s, runner, "live", seed=seed, count=count,
                deadline_s=deadline_s,
                total_budget_s=total_budget_s,
                implementation=implementation)
        return _err(f"unknown action {action!r}")
    except ValueError as exc:
        return _err(str(exc))


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "verify_fabric",
        description=(
            "Verification fabric over registry tools: contract "
            "checks, deterministic schema-generated cases, bounded "
            "property runs (valid cases must succeed; declared "
            "idempotency, output-schema and result-protocol "
            "honoured), argument fuzzing expecting typed refusal, "
            "contract-mutation scoring of the harness itself, "
            "failure minimization, and hash-chained proof receipts "
            "labelled fixture, live, or unknown by derived "
            "provenance (never caller-supplied). Live execution "
            "only for allowlisted or author-opted-in read-only, "
            "local-read-rung, no-confirmation, declared "
            "needs_brain=False tools, dispatched through "
            "ToolRegistry.call with an explicit read grant under "
            "one total wall-clock budget; every other tool is "
            "contract-checked only with execution refused by name "
            "and proof unknown. A deterministic registry sweep "
            "contract-checks every selected tool under an "
            "explicit cap (executing sweep only for eligible "
            "tools, under a hard sweep deadline, ledger capacity "
            "reserved before executing) and records outcomes in "
            "an append-only unkeyed-hash-chained proof ledger "
            "(recorded claims, not signed proof; import is "
            "extend-only and cannot roll history back) with "
            "latest-proof-per-tool and stale detection where "
            "fresh requires latest passed proof at a proven "
            "level on the current contract in-age, and "
            "stale-proof paydown planning/execution "
            "(plan_hash-bound, expected_plan_hash checked) "
            "where only executed passed proof on the current "
            "contract leaves debt and non-passing rows remain "
            "debt on replan, and a live registry proof sweep "
            "that resolves the real registry and its handlers "
            "(failed modules named, per-case capability rungs "
            "guarded, proof live only for executed allowlisted/"
            "opted-in live handlers, fixture never relabeled). "
            "This tool is not read-only: "
            "run/fuzz/sweep_run/live_sweep_run/"
            "ledger_paydown_run execute "
            "other tools and append ledger entries, "
            "ledger_import extends the ledger. "
            "action=<status|contract|generate|run|fuzz|mutate|"
            "ask|sweep|sweep_run|live_sweep|live_sweep_run|"
            "ledger_summary|ledger_latest|ledger_stale|"
            "ledger_export|ledger_import|ledger_paydown_plan|"
            "ledger_paydown_run>; plain words via text='verify "
            "tool <name> seed 7', 'fuzz <name>', 'sweep "
            "registry proofs', 'live registry proof sweep', "
            "'run live registry proof sweep cap 32', 'proof "
            "ledger summary', 'plan stale proof paydown', or "
            "'run pay down stale proofs' (negation/plan-only "
            "never executes). Caps refuse, never clamp."),
        capability=Capability.VERIFY_RUN,
        annotations={"read_only": False, "destructive": False,
                     "idempotent": False, "open_world": True},
        needs_brain=False,
        result_protocol="dict_ok",
        effects=_EFFECT_CARRIES_CONTENT,
        metadata={"graph": {
            "inputs": ["text.query", "tool.name"],
            "outputs": ["proof.receipt"],
            "cost": "local",
            "latency": "bounded",
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
    )
    def verify_fabric(action: str = "status", *, tool: str = "",
                      text: str = "", seed: int = 1,
                      count: int = 8, deadline_s: int = 5,
                      total_budget_s: int = DEFAULT_TOTAL_BUDGET_S,
                      cap: int | None = None, offset: int = 0,
                      sweep_deadline_s: int = 60,
                      max_age_s: int = 604_800,
                      expected_plan_hash: str = "",
                      append_ledger: bool = True,
                      ledger_data: dict[str, Any] | None = None,
                      ) -> dict[str, Any]:
        return verification_fabric(
            action, tool=tool, text=text, seed=seed, count=count,
            deadline_s=deadline_s, total_budget_s=total_budget_s,
            cap=cap, offset=offset,
            sweep_deadline_s=sweep_deadline_s,
            max_age_s=max_age_s,
            expected_plan_hash=expected_plan_hash or None,
            append_ledger=append_ledger,
            ledger_data=ledger_data)
