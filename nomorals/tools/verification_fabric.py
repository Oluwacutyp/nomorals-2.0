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

The proof coverage dashboard reads that evidence back over an
explicit registry denominator: per-tool state (live, fixture,
contract-only, blocked, stale, missing) from the chain-verified
ledger plus sweep rows, department/capability/surface
breakdowns, trend against a hash-bound prior snapshot, and the
top debt queue in paydown order, rendered as deterministic
escaped markdown/html/ascii. Fixture proof is never counted
live, and an unknown or partial denominator is named with null
or resolved-only percentages, never rounded up to the registry.

Proof trend alerts run rules over consecutive hash-bound
dashboard snapshots: coverage regression (live down, stale up,
missing up beyond strict thresholds), denominator change named
never silently rebaselined, fixture inflation (fixture up while
live flat or down), debt-queue growth, and stale-age breach.
Each alert carries severity, evidence snapshot hashes, and
recomputable delta arithmetic, deduped by rule + evidence hash;
acknowledgements are hash-chained receipts with actor and
expiry that never delete alert history and never count as a
fix, and quiet-period suppressions are explicit and receipted.
The output is a plain-word summary plus an escaped
markdown/html/ascii digest only — no external send happens or
is claimed, and an alert is a signal, never proof.

Alert delivery/escalation turns a hash-verified digest into
authorized envelopes for allowlisted channels and attempts
delivery only through an operator-injected sender seam: the
organ holds no credential and sends nothing itself, fixture
delivery is never live, acknowledged alerts pause delivery
without counting as fixed, unacknowledged critical/high alerts
escalate through explicit age tiers, and every attempt is a
hash-chained receipt with delivered envelopes never re-sent.

Delivery audit re-reads that evidence read-only: chain hashes
recomputed, expected envelopes/escalation re-derived from
digest+policy+age, ack-not-fixed and fixture-never-live
enforced as critical findings, allowlist/dedupe/cooldown and
partial/failed/dead-letter completeness named in a closed
finding vocabulary, secret-shaped evidence refused without
echo, and an unkeyed audit receipt whose verify action
recomputes it and refuses forged authority.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import html
import inspect
import json
import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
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

# ------------------------------------------------------------------
# Proof coverage dashboard: denominator-honest coverage, per-tool
# proof state, breakdowns, trend, and the top debt queue.
# ------------------------------------------------------------------

PROOF_STATES = ("live", "fixture", "contract_only", "blocked",
                "stale", "missing")
DASHBOARD_FORMATS = ("json", "markdown", "html", "ascii")
MAX_DASHBOARD_DEBT = 256
MAX_DASHBOARD_GROUPS = 512
MAX_DASHBOARD_RENDER_BYTES = 262_144
MAX_DASHBOARD_TRANSITIONS = 256
DASHBOARD_SNAPSHOT_FORMAT = (
    "verification-fabric-proof-dashboard-snapshot/1")
# Debt ordering extends the paydown ranks (contract changed, then
# no proof, then age) with the dashboard-only states. Fixture
# proof is real proof but not live proof, so it is debt last;
# contract-only eligible tools are one execution from proof.
_DASHBOARD_DEBT_RANK = {
    "contract_hash_changed": 0,
    "findings": 1,
    "deadline_skipped": 1,
    "no_proof": 2,
    "contract_findings": 3,
    "blocked_ineligible": 3,
    "unknown_outcome": 3,
    "age_exceeded": 4,
    "contract_only_not_executed": 5,
    "fixture_not_live": 6,
}


def _dashboard_specs(specs: Any) -> dict[str, dict[str, Any]]:
    if isinstance(specs, dict):
        spec_list = list(specs.values())
    else:
        spec_list = list(specs or [])
    if len(spec_list) > MAX_SWEEP_TOOLS:
        raise ValueError(
            f"dashboard denominator {len(spec_list)} exceeds cap "
            f"{MAX_SWEEP_TOOLS}; refused, never truncated into a "
            "smaller denominator")
    by_name: dict[str, dict[str, Any]] = {}
    for spec in spec_list:
        normalized = normalize_spec(spec)
        if not normalized["name"]:
            raise ValueError(
                "dashboard denominator holds an unnamed tool; "
                "refused, coverage over unnamed tools is fiction")
        if normalized["name"] in by_name:
            raise ValueError(
                f"duplicate tool name {normalized['name']!r} in "
                "dashboard denominator; refused")
        by_name[normalized["name"]] = normalized
    return by_name


def _dashboard_ledger(ledger: Any) -> tuple[dict[str, Any], dict]:
    """Latest entry per tool from a chain-verified ledger.

    Accepts a ProofLedger, its export object, or a raw entry
    list; every route re-verifies the hash chain, so a tampered
    or truncated ledger is refused, never dashboarded as proof.
    """
    if ledger is None:
        return {}, {"entries": 0, "head_hash": "genesis",
                    "chain_valid": True, "source": "none"}
    if isinstance(ledger, ProofLedger):
        book = ledger
        source = "ledger_object"
    elif isinstance(ledger, dict):
        book = ProofLedger.from_export(ledger)
        source = "ledger_export"
    elif isinstance(ledger, list):
        book = ProofLedger(ledger)
        source = "ledger_entries"
    else:
        raise ValueError(
            "dashboard ledger must be a ProofLedger, an export "
            "object, or an entry list")
    verified = book.verify()
    if not verified["chain_valid"]:
        raise ValueError(
            "dashboard ledger chain broken at index "
            f"{verified['broken_at']}: {verified['reason']}; "
            "refused")
    summary = book.summary()
    return book.latest_per_tool(), {
        "entries": summary["entries"],
        "head_hash": summary["head_hash"],
        "chain_valid": True, "source": source,
        "tools_covered": summary["tools_covered"],
    }


def _dashboard_sweep(sweep: Any) -> tuple[dict[str, Any], dict]:
    if sweep is None:
        return {}, {"rows": 0, "provenance": None,
                    "receipt_sha256": None}
    if not isinstance(sweep, dict) \
            or not isinstance(sweep.get("rows"), list):
        raise ValueError(
            "dashboard sweep must be a sweep object with a rows "
            "list")
    rows_in = sweep["rows"]
    if len(rows_in) > MAX_SWEEP_TOOLS:
        raise ValueError(
            f"dashboard sweep holds {len(rows_in)} rows, cap "
            f"{MAX_SWEEP_TOOLS}; refused, never truncated")
    provenance = sweep.get("provenance")
    by_tool: dict[str, dict[str, Any]] = {}
    for row in rows_in:
        if not isinstance(row, dict) \
                or not str(row.get("tool") or ""):
            raise ValueError("dashboard sweep row has no tool name")
        tool = str(row["tool"])
        if tool in by_tool:
            raise ValueError(
                f"duplicate sweep row for {tool!r}; refused, "
                "one state per tool")
        level = row.get("proof_level", "unknown")
        if level not in PROOF_LEVELS:
            raise ValueError(
                f"sweep row {tool!r} proof_level {level!r} "
                "unknown; refused")
        if level == "live" and provenance != "live_registry":
            raise ValueError(
                f"sweep row {tool!r} claims live proof from "
                f"{provenance!r} provenance; live proof needs "
                "live_registry provenance, fixture proof is "
                "never relabeled live, refused")
        by_tool[tool] = row
    return by_tool, {
        "rows": len(by_tool),
        "provenance": provenance or "caller_supplied_sweep",
        "receipt_sha256": (sweep.get("live_sweep_receipt_sha256")
                           or sweep.get("sweep_receipt_sha256")),
        "action": sweep.get("action"),
    }


def _dashboard_department(spec: dict[str, Any]) -> tuple[str, str]:
    metadata = spec.get("metadata") or {}
    for key in ("department", "dept", "category", "group"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:128], f"metadata.{key}"
    return "undeclared", "undeclared"


def _dashboard_surfaces(spec: dict[str, Any]) -> list[str]:
    metadata = spec.get("metadata") or {}
    graph = metadata.get("graph") \
        if isinstance(metadata.get("graph"), dict) else {}
    raw = metadata.get("surfaces") or graph.get("surfaces")
    if isinstance(raw, (list, tuple)):
        surfaces = sorted({str(s).strip()[:128] for s in raw
                           if str(s).strip()})
        if surfaces:
            return surfaces
    return ["undeclared"]


def _pct(numerator: int, denominator: int | None) -> float | None:
    if not denominator:
        return None
    return round(100.0 * numerator / denominator, 2)


def _dashboard_breakdown(rows: list[dict[str, Any]], key: str,
                         *, multi: bool = False) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        names = row[key] if multi else [row[key]]
        for name in names:
            group = groups.setdefault(name, {
                "total": 0,
                "by_state": {state: 0 for state in PROOF_STATES},
            })
            group["total"] += 1
            group["by_state"][row["state"]] += 1
    if len(groups) > MAX_DASHBOARD_GROUPS:
        raise ValueError(
            f"dashboard {key} breakdown holds {len(groups)} "
            f"groups, cap {MAX_DASHBOARD_GROUPS}; refused, "
            "never folded silently")
    for group in groups.values():
        group["live_pct"] = _pct(group["by_state"]["live"],
                                 group["total"])
        group["executed_pct"] = _pct(
            group["by_state"]["live"]
            + group["by_state"]["fixture"], group["total"])
    return {name: groups[name] for name in sorted(groups)}


def _dashboard_snapshot(denominator: dict[str, Any],
                        counts: dict[str, int],
                        rows: list[dict[str, Any]]) -> dict[str, Any]:
    body = {
        "format": DASHBOARD_SNAPSHOT_FORMAT,
        "denominator": denominator,
        "counts_by_state": counts,
        "tool_states": {row["tool"]: row["state"]
                        for row in rows},
    }
    return {**body, "snapshot_sha256": _sha(body)}


def _verify_dashboard_snapshot(prior: Any) -> dict[str, Any]:
    if not isinstance(prior, dict):
        raise ValueError("prior dashboard snapshot must be an object")
    if prior.get("format") != DASHBOARD_SNAPSHOT_FORMAT:
        raise ValueError(
            f"prior snapshot format {prior.get('format')!r} != "
            f"{DASHBOARD_SNAPSHOT_FORMAT!r}; refused")
    states = prior.get("tool_states")
    counts = prior.get("counts_by_state")
    if not isinstance(states, dict) \
            or len(states) > MAX_SWEEP_TOOLS \
            or not all(isinstance(k, str) and v in PROOF_STATES
                       for k, v in states.items()):
        raise ValueError(
            "prior snapshot tool_states invalid or over cap; "
            "refused")
    if not isinstance(counts, dict) or any(
            counts.get(state) != sum(
                1 for value in states.values() if value == state)
            for state in PROOF_STATES):
        raise ValueError(
            "prior snapshot counts do not match its tool states; "
            "refused")
    body = {key: prior.get(key) for key in (
        "format", "denominator", "counts_by_state", "tool_states")}
    if prior.get("snapshot_sha256") != _sha(body):
        raise ValueError(
            "prior snapshot hash mismatch; trend against a "
            "tampered snapshot is refused")
    return prior


def proof_coverage_dashboard(
        specs: Any = None, *, ledger: Any = None,
        sweep: Any = None, prior_snapshot: Any = None,
        max_age_s: int = 604_800, cap: int = 64, offset: int = 0,
        dashboard_format: str = "json",
        now: str | None = None,
        denominator_source: str | None = None,
        registry_complete: bool | None = None,
        failed_modules: Any = None,
        unresolved_tools: Any = None,
        registry_fingerprint: str | None = None,
        ) -> dict[str, Any]:
    """Proof coverage over an explicit registry denominator.

    Per-tool state precedence (never inflated): fresh executed
    ``passed`` proof reads ``live`` or ``fixture`` by its own
    provenance (fixture is never counted live); passed proof
    whose contract hash moved or whose age exceeds ``max_age_s``
    reads ``stale``; attempted-and-failed or execution-ineligible
    tools read ``blocked`` with blockers named; statically
    checked eligible tools read ``contract_only``; eligible
    tools with no evidence read ``missing``. With no ``specs``
    the denominator is unknown by name: evidence rows are shown
    and every coverage percentage is null, never computed over
    the evidence subset as if it were the registry. A partial
    registry (failed modules) percentages over the resolved
    denominator only and says so. Nothing executes and nothing
    is appended; the dashboard is a read.
    """
    if dashboard_format not in DASHBOARD_FORMATS:
        raise ValueError(
            f"dashboard_format must be one of {DASHBOARD_FORMATS}, "
            f"got {dashboard_format!r}")
    cap = _bounded_int(cap, "cap", 1, MAX_DASHBOARD_DEBT)
    offset = _bounded_int(offset, "offset", 0, MAX_SWEEP_TOOLS)
    max_age_s = _bounded_int(max_age_s, "max_age_s", 0,
                             MAX_PROOF_AGE_S)
    moment = _parse_time(now) if now else datetime.now(timezone.utc)
    latest, ledger_info = _dashboard_ledger(ledger)
    sweep_rows, sweep_info = _dashboard_sweep(sweep)
    unresolved = {str(name) for name in (unresolved_tools or [])}
    failed = None
    if failed_modules is not None:
        failed = [{
            "module": str(entry.get("module", ""))[:200]
            if isinstance(entry, dict) else str(entry)[:200],
            "error": str(entry.get("error", ""))[:300]
            if isinstance(entry, dict) else "",
        } for entry in list(failed_modules)]
        if registry_complete is None:
            registry_complete = not failed
    if specs is None:
        by_name: dict[str, dict[str, Any]] = {}
        universe = sorted(set(latest) | set(sweep_rows))
        denominator_tools: int | None = None
        source = denominator_source or "unknown_no_registry_input"
    else:
        by_name = _dashboard_specs(specs)
        universe = sorted(by_name)
        denominator_tools = len(by_name)
        source = denominator_source or "injected_specs"
    fingerprint = registry_fingerprint
    if fingerprint is None and by_name:
        fingerprint = _sha([{
            "tool": name,
            "contract_hash": contract_hash(by_name[name]),
        } for name in universe])
    denominator = {
        "tools": denominator_tools,
        "source": source,
        "complete": registry_complete,
        "fingerprint_sha256": fingerprint,
        "failed_modules": failed[:64] if failed is not None else None,
        "failed_modules_truncated": (
            max(0, len(failed) - 64) if failed is not None else None),
        "unresolved_tools": sorted(unresolved)[:64],
        "unknown_beyond_resolved": bool(failed),
        "note": (
            "denominator unknown: no registry input, percentages "
            "are null and evidence rows are not a registry"
            if denominator_tools is None else
            "percentages cover the resolved denominator only; "
            "failed modules may hold tools this dashboard "
            "cannot see" if failed else
            "registry completeness unreported; percentages cover "
            "the resolved denominator"
            if registry_complete is None else
            "denominator is the resolved registry"),
    }
    rows: list[dict[str, Any]] = []
    for tool in universe:
        spec = by_name.get(tool)
        entry = latest.get(tool)
        sweep_row = sweep_rows.get(tool)
        current_hash = contract_hash(spec) if spec else None
        blockers: list[str] = []
        findings: list[str] = []
        eligible = guarded_eligible = live_eligible = False
        contract_clean = None
        if spec is not None:
            contract = contract_check(spec)
            contract_clean = contract["contract_clean"]
            findings = [f["code"] for f in contract["findings"]]
            safety = safety_class(spec)
            guarded = safety_class(spec, guarded=True)
            blockers = list(safety["blockers"])
            if safety["safe_to_execute"] \
                    and not callable(spec["fn"]):
                blockers.append("no callable handler to execute")
            if findings:
                blockers.append("contract findings: "
                                + ",".join(findings))
            if tool in unresolved:
                blockers.append(
                    "handler unresolved in registry resolution")
            eligible = bool(safety["safe_to_execute"]
                            and callable(spec["fn"])
                            and contract_clean
                            and tool not in unresolved)
            live_eligible = bool(
                safety["live_execution_allowed"]
                and callable(spec["fn"])
                and contract_clean
                and tool not in unresolved)
            guarded_eligible = bool(
                guarded["safe_to_execute"]
                and callable(spec["fn"]) and contract_clean
                and tool not in unresolved)
        elif sweep_row is not None:
            blockers = [str(b)[:300] for b in
                        (sweep_row.get("blockers") or [])][:16]
            eligible = bool(sweep_row.get("eligible_to_execute"))
            guarded_eligible = eligible
            contract_clean = sweep_row.get("contract_clean")
        # Passed-proof candidates from ledger + sweep evidence.
        candidates: list[dict[str, Any]] = []
        if entry is not None \
                and entry["outcome"] == "passed" \
                and entry["proof_level"] in ("live", "fixture"):
            reasons = []
            if current_hash is not None \
                    and entry["contract_hash"] != current_hash:
                reasons.append("contract_hash_changed")
            age_s = int((moment - _parse_time(
                entry["recorded_at"])).total_seconds())
            if age_s < 0:
                reasons.append("recorded_in_future")
            if age_s > max_age_s:
                reasons.append("age_exceeded")
            candidates.append({
                "source": "ledger",
                "proof_level": entry["proof_level"],
                "stale_reasons": reasons, "age_s": age_s})
        if sweep_row is not None \
                and sweep_row.get("outcome") == "passed" \
                and sweep_row.get("executed") \
                and sweep_row.get("proof_level") in (
                    "live", "fixture"):
            reasons = []
            row_hash = sweep_row.get("contract_hash")
            if current_hash is not None and row_hash \
                    and row_hash != current_hash:
                reasons.append("contract_hash_changed")
            candidates.append({
                "source": "sweep",
                "proof_level": sweep_row["proof_level"],
                "stale_reasons": reasons, "age_s": None})
        fresh = [c for c in candidates if not c["stale_reasons"]]
        outcomes = [str(x.get("outcome") or "") for x in
                    (entry, sweep_row) if x is not None]
        age_s = None
        if entry is not None:
            age_s = int((moment - _parse_time(
                entry["recorded_at"])).total_seconds())
        if fresh:
            state = ("live" if any(
                c["proof_level"] == "live" for c in fresh)
                else "fixture")
            proof_level = state
            primary_reason = (None if state == "live"
                              else "fixture_not_live")
            stale_reasons: list[str] = []
        elif candidates:
            state = "stale"
            proof_level = ("live" if any(
                c["proof_level"] == "live" for c in candidates)
                else "fixture")
            stale_reasons = sorted({
                reason for c in candidates
                for reason in c["stale_reasons"]})
            primary_reason = (
                "contract_hash_changed"
                if "contract_hash_changed" in stale_reasons
                else "recorded_in_future"
                if "recorded_in_future" in stale_reasons
                else "age_exceeded")
        elif any(outcome in ("findings", "deadline_skipped",
                             "contract_findings")
                 for outcome in outcomes):
            state, proof_level = "blocked", "unknown"
            stale_reasons = []
            primary_reason = next(
                outcome for outcome in outcomes if outcome in (
                    "findings", "deadline_skipped",
                    "contract_findings"))
        elif outcomes and any(
                outcome not in ("contract_only",)
                for outcome in outcomes):
            state, proof_level = "blocked", "unknown"
            stale_reasons = []
            primary_reason = "unknown_outcome"
            blockers = blockers + [
                f"unrecognized proof outcome {outcome!r}; "
                "never counted as proof"
                for outcome in outcomes
                if outcome not in ("contract_only",)]
        elif blockers:
            state, proof_level = "blocked", "unknown"
            stale_reasons = []
            primary_reason = ("contract_findings" if findings
                              else "blocked_ineligible")
        elif outcomes:
            state, proof_level = "contract_only", "unknown"
            stale_reasons = []
            primary_reason = "contract_only_not_executed"
        else:
            state, proof_level = "missing", "unknown"
            stale_reasons = []
            primary_reason = "no_proof"
        if state == "live":
            route = "none_live_proven"
        elif eligible:
            route = ("upgrade_to_live"
                     if state == "fixture" and live_eligible
                     else "fixture_only_live_requires_"
                          "allowlist_or_opt_in"
                     if state == "fixture" else "execute")
        elif guarded_eligible:
            route = "live_sweep_guarded_execute"
        else:
            route = "external_proof_required"
        department, department_source = (
            _dashboard_department(spec) if spec is not None
            else ("undeclared", "undeclared"))
        rows.append({
            "tool": tool, "state": state,
            "proof_level": proof_level,
            "primary_reason": primary_reason,
            "stale_reasons": stale_reasons,
            "contract_hash": current_hash,
            "contract_clean": contract_clean,
            "findings": findings,
            "capability": (spec["capability"] or "undeclared"
                           if spec is not None else
                           str((sweep_row or {}).get(
                               "capability") or "undeclared")),
            "department": department,
            "department_source": department_source,
            "surfaces": (_dashboard_surfaces(spec)
                         if spec is not None else ["undeclared"]),
            "eligible_to_execute": eligible,
            "live_execution_allowed": live_eligible,
            "guarded_eligible": guarded_eligible,
            "blockers": blockers,
            "blocker_kinds": sorted({_blocker_kind(b)
                                     for b in blockers}),
            "evidence_sources": sorted(
                (["ledger"] if entry is not None else [])
                + (["sweep"] if sweep_row is not None else [])),
            "ledger_seq": entry["seq"] if entry else None,
            "ledger_outcome": entry["outcome"] if entry else None,
            "sweep_outcome": (sweep_row.get("outcome")
                              if sweep_row else None),
            "recorded_at": entry["recorded_at"] if entry else None,
            "age_s": age_s,
            "paydown_route": route,
        })
    counts = {state: 0 for state in PROOF_STATES}
    for row in rows:
        counts[row["state"]] += 1
    executed = counts["live"] + counts["fixture"]
    coverage = {
        "live": {"numerator": counts["live"],
                 "denominator": denominator_tools,
                 "pct": _pct(counts["live"], denominator_tools)},
        "fixture": {"numerator": counts["fixture"],
                    "denominator": denominator_tools,
                    "pct": _pct(counts["fixture"],
                                denominator_tools)},
        "executed_including_fixture": {
            "numerator": executed,
            "denominator": denominator_tools,
            "pct": _pct(executed, denominator_tools),
            "note": "fixture included; this is not live coverage"},
        "contract_only": {
            "numerator": counts["contract_only"],
            "denominator": denominator_tools,
            "pct": _pct(counts["contract_only"],
                        denominator_tools)},
        "debt_not_live": {
            "numerator": len(rows) - counts["live"],
            "denominator": denominator_tools,
            "pct": _pct(len(rows) - counts["live"],
                        denominator_tools)},
    }
    debt = [row for row in rows if row["state"] != "live"]
    debt.sort(key=lambda r: (
        _DASHBOARD_DEBT_RANK[r["primary_reason"]],
        -(r["age_s"] if r["age_s"] is not None else -1),
        r["tool"]))
    selected_debt = debt[offset:offset + cap]
    truncated = max(0, len(debt) - offset - len(selected_debt))
    snapshot = _dashboard_snapshot(denominator, counts, rows)
    if prior_snapshot is None:
        trend: dict[str, Any] = {
            "available": False,
            "reason": "no prior snapshot supplied; pass this "
                      "dashboard's snapshot back to trend",
            "prior_snapshot_sha256": None,
        }
    else:
        prior = _verify_dashboard_snapshot(prior_snapshot)
        prior_states = prior["tool_states"]
        current_states = snapshot["tool_states"]
        transitions = [{
            "tool": tool, "from": prior_states[tool],
            "to": current_states[tool],
        } for tool in sorted(set(prior_states) & set(current_states))
            if prior_states[tool] != current_states[tool]]
        prior_denominator = (prior.get("denominator") or {}).get(
            "tools")
        trend = {
            "available": True,
            "prior_snapshot_sha256": prior["snapshot_sha256"],
            "denominator_changed": (
                prior_denominator != denominator_tools),
            "denominator_delta": (
                denominator_tools - prior_denominator
                if isinstance(prior_denominator, int)
                and denominator_tools is not None else None),
            "counts_delta": {
                state: counts[state]
                - prior["counts_by_state"][state]
                for state in PROOF_STATES},
            "live_pct_delta": (
                round(coverage["live"]["pct"] - _pct(
                    prior["counts_by_state"]["live"],
                    prior_denominator), 2)
                if coverage["live"]["pct"] is not None
                and _pct(prior["counts_by_state"]["live"],
                         prior_denominator) is not None
                else None),
            "improved_to_live": sum(
                1 for t in transitions if t["to"] == "live"),
            "regressed_from_live": sum(
                1 for t in transitions if t["from"] == "live"),
            "transitions": transitions[
                :MAX_DASHBOARD_TRANSITIONS],
            "transitions_truncated": max(
                0, len(transitions) - MAX_DASHBOARD_TRANSITIONS),
            "tools_added": sorted(
                set(current_states) - set(prior_states))[:256],
            "tools_removed": sorted(
                set(prior_states) - set(current_states))[:256],
        }
    orphans = sorted((set(latest) | set(sweep_rows))
                     - set(universe)) if specs is not None else []
    dashboard: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "dashboard",
        "checked_at": moment.isoformat(),
        "max_age_s": max_age_s,
        "denominator": denominator,
        "counts_by_state": counts,
        "coverage": coverage,
        "rows": rows,
        "breakdowns": {
            "by_department": _dashboard_breakdown(
                rows, "department"),
            "by_capability": _dashboard_breakdown(
                rows, "capability"),
            "by_surface": _dashboard_breakdown(
                rows, "surfaces", multi=True),
            "surface_note": "a tool counts once per declared "
                            "surface; surface totals may exceed "
                            "the denominator",
        },
        "debt_queue": {
            "debt_total": len(debt), "offset": offset,
            "cap": cap, "selected": len(selected_debt),
            "truncated": truncated,
            "next_offset": (offset + len(selected_debt)
                            if truncated else None),
            "ordering": "contract-changed stale, failed proof, "
                        "missing, blocked, age-stale, "
                        "contract-only, fixture-not-live; "
                        "oldest proof first inside a class, "
                        "then tool name",
            "queue": [{
                "tool": row["tool"], "state": row["state"],
                "primary_reason": row["primary_reason"],
                "paydown_route": row["paydown_route"],
                "eligible_to_execute":
                    row["eligible_to_execute"],
                "age_s": row["age_s"],
                "blocker_kinds": row["blocker_kinds"],
            } for row in selected_debt],
        },
        "evidence": {"ledger": ledger_info, "sweep": sweep_info},
        "not_in_denominator": orphans[:256],
        "not_in_denominator_truncated": max(0, len(orphans) - 256),
        "trend": trend,
        "snapshot": snapshot,
        "honesty": "live counts only fresh executed passed proof "
                   "with live provenance on the current contract; "
                   "fixture is counted separately and never as "
                   "live; contract-only, blocked, stale, and "
                   "missing are debt by name; an unknown or "
                   "partial denominator is named, never rounded "
                   "up to the registry; ledger entries are "
                   "unauthenticated recorded claims (unkeyed "
                   "hash chain), not signed proof",
    }
    dashboard["dashboard_receipt_sha256"] = _sha({
        "denominator": denominator, "counts_by_state": counts,
        "coverage": coverage,
        "rows": [{key: row[key] for key in (
            "tool", "state", "proof_level", "primary_reason",
            "contract_hash", "ledger_seq", "sweep_outcome")}
            for row in rows],
        "debt_tools": [row["tool"] for row in selected_debt],
        "snapshot_sha256": snapshot["snapshot_sha256"],
        "prior_snapshot_sha256": trend["prior_snapshot_sha256"],
        "max_age_s": max_age_s,
    })
    if dashboard_format != "json":
        rendered = render_proof_dashboard(dashboard,
                                          dashboard_format)
        dashboard["rendered"] = {
            "format": dashboard_format,
            "content": rendered,
            "bytes": len(rendered.encode()),
            "sha256": hashlib.sha256(
                rendered.encode()).hexdigest(),
        }
    else:
        dashboard["rendered"] = None
    return dashboard


def _md_escape(value: Any) -> str:
    text = str(value).replace("\\", "\\\\")
    for char in ("|", "`", "<", ">", "[", "]"):
        text = text.replace(char, "\\" + char)
    return " ".join(text.splitlines())[:300]


def _ascii_text(value: Any) -> str:
    text = str(value).encode("ascii", "replace").decode()
    return "".join(char if 32 <= ord(char) < 127 else "?"
                   for char in text)[:300]


def render_proof_dashboard(dashboard: dict[str, Any],
                           dashboard_format: str) -> str:
    """Deterministic escaped rendering of a dashboard dict.

    Same dashboard in, same bytes out: groups and debt render in
    the dashboard's own sorted order, every interpolated name is
    escaped for the target format, and an over-cap rendering is
    refused rather than truncated mid-table.
    """
    if dashboard_format not in ("markdown", "html", "ascii"):
        raise ValueError(
            f"render format must be markdown, html, or ascii, "
            f"got {dashboard_format!r}")
    denominator = dashboard["denominator"]
    counts = dashboard["counts_by_state"]
    coverage = dashboard["coverage"]
    denom_text = (
        "unknown (no registry input; percentages are null)"
        if denominator["tools"] is None else
        f"{denominator['tools']} resolved tools "
        f"({denominator['source']}, complete="
        f"{denominator['complete']})")
    live_pct = coverage["live"]["pct"]
    live_text = ("unknown" if live_pct is None
                 else f"{live_pct:.2f}%")
    debt = dashboard["debt_queue"]["queue"]
    breakdowns = []
    for label, key in (("department", "by_department"),
                       ("capability", "by_capability"),
                       ("surface", "by_surface")):
        groups = dashboard["breakdowns"][key]
        ordered = sorted(groups.items(),
                         key=lambda item: (-item[1]["total"],
                                           item[0]))[:64]
        breakdowns.append((label, ordered,
                           max(0, len(groups) - len(ordered))))
    if dashboard_format == "markdown":
        lines = [
            "# Proof coverage dashboard", "",
            f"- Denominator: {_md_escape(denom_text)}",
            f"- Live coverage: {counts['live']} tools "
            f"({live_text}); fixture {counts['fixture']} "
            "(never counted live)",
            f"- Receipt: `{dashboard['dashboard_receipt_sha256']}`",
            "", "| State | Tools |", "| --- | ---: |",
        ]
        lines += [f"| {state} | {counts[state]} |"
                  for state in PROOF_STATES]
        for label, ordered, extra in breakdowns:
            lines += ["", f"## By {label}", "",
                      "| Group | Total | Live | Fixture | "
                      "Debt |", "| --- | ---: | ---: | ---: | "
                      "---: |"]
            for name, group in ordered:
                by_state = group["by_state"]
                lines.append(
                    f"| {_md_escape(name)} | {group['total']} | "
                    f"{by_state['live']} | {by_state['fixture']} "
                    f"| {group['total'] - by_state['live']} |")
            if extra:
                lines.append(f"\n_{extra} more groups not "
                             "rendered._")
        lines += ["", "## Top proof debt", "",
                  "| Tool | State | Reason | Route |",
                  "| --- | --- | --- | --- |"]
        lines += [
            f"| {_md_escape(row['tool'])} | {row['state']} | "
            f"{_md_escape(row['primary_reason'])} | "
            f"{_md_escape(row['paydown_route'])} |"
            for row in debt]
        lines += ["", f"_{_md_escape(dashboard['honesty'])}_"]
        rendered = "\n".join(lines) + "\n"
    elif dashboard_format == "html":
        esc = html.escape
        state_rows = "".join(
            f"<tr><td>{esc(state)}</td><td>{counts[state]}</td>"
            "</tr>" for state in PROOF_STATES)
        sections = []
        for label, ordered, extra in breakdowns:
            group_rows = "".join(
                f"<tr><td>{esc(name)}</td>"
                f"<td>{group['total']}</td>"
                f"<td>{group['by_state']['live']}</td>"
                f"<td>{group['by_state']['fixture']}</td>"
                f"<td>{group['total'] - group['by_state']['live']}"
                "</td></tr>" for name, group in ordered)
            note = (f"<p>{extra} more groups not rendered.</p>"
                    if extra else "")
            sections.append(
                f"<h2>By {esc(label)}</h2><table><thead><tr>"
                "<th>Group</th><th>Total</th><th>Live</th>"
                "<th>Fixture</th><th>Debt</th></tr></thead>"
                f"<tbody>{group_rows}</tbody></table>{note}")
        debt_rows = "".join(
            f"<tr><td>{esc(row['tool'])}</td>"
            f"<td>{esc(row['state'])}</td>"
            f"<td>{esc(str(row['primary_reason']))}</td>"
            f"<td>{esc(row['paydown_route'])}</td></tr>"
            for row in debt)
        rendered = (
            "<section class=\"proof-coverage-dashboard\">"
            "<h1>Proof coverage dashboard</h1>"
            f"<p>Denominator: {esc(denom_text)}</p>"
            f"<p>Live coverage: {counts['live']} tools "
            f"({esc(live_text)}); fixture {counts['fixture']} "
            "(never counted live)</p>"
            f"<p>Receipt: <code>"
            f"{esc(dashboard['dashboard_receipt_sha256'])}"
            "</code></p>"
            "<table><thead><tr><th>State</th><th>Tools</th>"
            f"</tr></thead><tbody>{state_rows}</tbody></table>"
            + "".join(sections)
            + "<h2>Top proof debt</h2><table><thead><tr>"
            "<th>Tool</th><th>State</th><th>Reason</th>"
            "<th>Route</th></tr></thead><tbody>"
            f"{debt_rows}</tbody></table>"
            f"<p>{esc(dashboard['honesty'])}</p></section>\n")
    else:
        total = max(1, sum(counts.values()))
        lines = [
            "Proof coverage dashboard",
            f"Denominator: {_ascii_text(denom_text)}",
            f"Live coverage: {counts['live']} tools "
            f"({live_text}); fixture {counts['fixture']} "
            "(never counted live)",
            f"Receipt: {dashboard['dashboard_receipt_sha256']}",
            "",
        ]
        for state in PROOF_STATES:
            bar = "#" * round(30 * counts[state] / total)
            lines.append(
                f"{state:<14} {counts[state]:>5} "
                f"{bar:<30}")
        for label, ordered, extra in breakdowns:
            lines += ["", f"By {label}:"]
            lines += [
                f"  {_ascii_text(name):<40} "
                f"total={group['total']} "
                f"live={group['by_state']['live']} "
                f"fixture={group['by_state']['fixture']}"
                for name, group in ordered]
            if extra:
                lines.append(f"  ... {extra} more groups not "
                             "rendered")
        lines += ["", "Top proof debt:"]
        lines += [
            f"  {_ascii_text(row['tool'])} [{row['state']}] "
            f"{_ascii_text(row['primary_reason'])} -> "
            f"{_ascii_text(row['paydown_route'])}"
            for row in debt]
        lines += ["", _ascii_text(dashboard["honesty"])]
        rendered = "\n".join(lines) + "\n"
    if len(rendered.encode()) > MAX_DASHBOARD_RENDER_BYTES:
        raise ValueError(
            f"dashboard rendering {len(rendered.encode())} bytes "
            f"exceeds cap {MAX_DASHBOARD_RENDER_BYTES}; refused, "
            "never truncated mid-table")
    return rendered


# ------------------------------------------------------------------
# Proof trend alerts: rules over hash-bound dashboard snapshots.
# An alert is a named regression signal, never proof; an
# acknowledgement is a receipt that someone saw it, never a fix;
# fixture growth while live is flat or falling is inflation, not
# coverage. Digests only: nothing is sent anywhere from here.
# ------------------------------------------------------------------

ALERT_FORMAT = "verification-fabric-proof-trend-alerts/1"
ALERT_ACK_FORMAT = "verification-fabric-proof-alert-ack/1"
ALERT_SUPPRESSION_FORMAT = (
    "verification-fabric-proof-alert-suppression/1")
ALERT_RULES = (
    "coverage_regression_live_down",
    "coverage_regression_stale_up",
    "coverage_regression_missing_up",
    "denominator_changed",
    "denominator_unknown",
    "fixture_inflation",
    "debt_queue_growth",
    "stale_age_breach",
)
ALERT_SEVERITIES = ("critical", "high", "medium", "low")
MAX_ALERT_SNAPSHOTS = 64
MAX_ALERTS = 512
MAX_ALERT_ACKS = 512
MAX_ALERT_SUPPRESSIONS = 128
MAX_ALERT_PAGE = 256
MAX_ALERT_TOOLS = 64
# Thresholds are strict exclusive bounds: a rule fires only when
# the adverse magnitude is greater than its threshold, so a delta
# exactly at the threshold is named in the arithmetic but does
# not fire. Defaults fire on any adverse movement at all.
ALERT_THRESHOLD_DEFAULTS = {
    "live_drop": 0,
    "stale_rise": 0,
    "missing_rise": 0,
    "fixture_rise": 0,
    "debt_growth": 0,
    "denominator_delta": 0,
    "stale_age_s": 604_800,
}


def _alert_thresholds(thresholds: Any) -> dict[str, int]:
    merged = dict(ALERT_THRESHOLD_DEFAULTS)
    if thresholds is None:
        return merged
    if not isinstance(thresholds, dict):
        raise ValueError("alert thresholds must be an object")
    for key, value in thresholds.items():
        if key not in ALERT_THRESHOLD_DEFAULTS:
            raise ValueError(
                f"unknown alert threshold {key!r}; known: "
                f"{sorted(ALERT_THRESHOLD_DEFAULTS)}; refused, "
                "a typo must not silently widen a rule")
        high = (MAX_PROOF_AGE_S if key == "stale_age_s"
                else MAX_SWEEP_TOOLS)
        merged[key] = _bounded_int(
            value, f"threshold {key}", 0, high)
    return merged


def _alert_actor(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 128:
        raise ValueError(
            f"{field} must be 1..128 characters; an unnamed "
            "actor cannot acknowledge or suppress an alert")
    return text


def _verify_ack_chain(acknowledgements: Any) -> list[dict]:
    """Validate hash-chained ack receipts; tamper is refused."""
    if acknowledgements is None:
        return []
    if not isinstance(acknowledgements, list):
        raise ValueError("acknowledgements must be a list of "
                         "ack receipts")
    if len(acknowledgements) > MAX_ALERT_ACKS:
        raise ValueError(
            f"{len(acknowledgements)} ack receipts exceeds cap "
            f"{MAX_ALERT_ACKS}; refused, never truncated into a "
            "shorter history")
    receipts = []
    prev = "genesis"
    for index, receipt in enumerate(acknowledgements):
        if not isinstance(receipt, dict) \
                or receipt.get("format") != ALERT_ACK_FORMAT:
            raise ValueError(
                f"ack receipt {index} format is not "
                f"{ALERT_ACK_FORMAT!r}; refused")
        body = {key: receipt.get(key) for key in (
            "format", "seq", "alert_dedupe_key", "rule",
            "evidence_sha256", "actor", "reason",
            "acknowledged_at", "expires_at",
            "prev_receipt_sha256")}
        if receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or not _is_hash(receipt.get("alert_dedupe_key")) \
                or not _is_hash(receipt.get("evidence_sha256")) \
                or receipt.get("rule") not in ALERT_RULES:
            raise ValueError(
                f"ack chain broken at receipt {index}: seq, "
                "prev hash, or alert binding invalid; refused")
        _alert_actor(receipt.get("actor"), "ack actor")
        _parse_time(receipt.get("acknowledged_at"))
        _parse_time(receipt.get("expires_at"))
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"ack receipt {index} hash mismatch; a tampered "
                "acknowledgement history is refused")
        prev = receipt["receipt_sha256"]
        receipts.append(receipt)
    return receipts


def acknowledge_proof_alert(alert: Any, *, actor: Any,
                            reason: Any = "",
                            expires_at: Any,
                            acknowledgements: Any = None,
                            now: str | None = None) -> dict[str, Any]:
    """Append a hash-chained acknowledgement receipt for an alert.

    The receipt binds the alert's dedupe key, rule, and evidence
    hash to an actor and an expiry. Acknowledging never deletes
    or edits the alert or any earlier receipt, and it is not a
    fix: the regression stands until the evidence moves.
    """
    if not isinstance(alert, dict) \
            or not _is_hash(alert.get("dedupe_key")) \
            or alert.get("rule") not in ALERT_RULES \
            or not _is_hash(alert.get("evidence_sha256")):
        raise ValueError(
            "acknowledge needs an alert object with dedupe_key, "
            "rule, and evidence_sha256 from proof_trend_alerts")
    moment = _parse_time(now) if now else datetime.now(timezone.utc)
    expiry = _parse_time(expires_at)
    if expiry <= moment:
        raise ValueError(
            "ack expires_at must be after now; an already-expired "
            "acknowledgement acknowledges nothing")
    chain = _verify_ack_chain(acknowledgements)
    if len(chain) >= MAX_ALERT_ACKS:
        raise ValueError(
            f"ack chain at cap {MAX_ALERT_ACKS}; refused")
    body = {
        "format": ALERT_ACK_FORMAT,
        "seq": len(chain) + 1,
        "alert_dedupe_key": alert["dedupe_key"],
        "rule": alert["rule"],
        "evidence_sha256": alert["evidence_sha256"],
        "actor": _alert_actor(actor, "ack actor"),
        "reason": str(reason or "")[:500],
        "acknowledged_at": moment.isoformat(),
        "expires_at": expiry.isoformat(),
        "prev_receipt_sha256": (
            chain[-1]["receipt_sha256"] if chain else "genesis"),
    }
    receipt = {**body, "receipt_sha256": _sha(body)}
    return {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_ack",
        "receipt": receipt,
        "acknowledgements": chain + [receipt],
        "chain_head_sha256": receipt["receipt_sha256"],
        "honesty": "acknowledgement records that a named actor "
                   "saw the alert until the expiry; it is not a "
                   "fix, deletes no alert history, and the alert "
                   "returns to active when the ack expires",
    }


def _alert_suppressions(suppressions: Any,
                        moment: datetime) -> list[dict]:
    if suppressions is None:
        return []
    if not isinstance(suppressions, list):
        raise ValueError("suppressions must be a list of "
                         "quiet-period windows")
    if len(suppressions) > MAX_ALERT_SUPPRESSIONS:
        raise ValueError(
            f"{len(suppressions)} suppression windows exceeds "
            f"cap {MAX_ALERT_SUPPRESSIONS}; refused")
    windows = []
    for index, window in enumerate(suppressions):
        if not isinstance(window, dict):
            raise ValueError(f"suppression {index} must be an "
                             "object")
        rule = window.get("rule") or "*"
        if rule != "*" and rule not in ALERT_RULES:
            raise ValueError(
                f"suppression {index} rule {rule!r} unknown; "
                "refused")
        dedupe = window.get("alert_dedupe_key")
        if dedupe is not None and not _is_hash(dedupe):
            raise ValueError(
                f"suppression {index} alert_dedupe_key invalid")
        starts = _parse_time(window.get("starts_at"))
        ends = _parse_time(window.get("ends_at"))
        if ends <= starts:
            raise ValueError(
                f"suppression {index} ends_at must be after "
                "starts_at; a backwards quiet period is refused")
        body = {
            "format": ALERT_SUPPRESSION_FORMAT,
            "rule": rule,
            "alert_dedupe_key": dedupe,
            "actor": _alert_actor(
                window.get("actor"), "suppression actor"),
            "reason": str(window.get("reason") or "")[:500],
            "starts_at": starts.isoformat(),
            "ends_at": ends.isoformat(),
        }
        windows.append({
            **body,
            "active_now": starts <= moment < ends,
            "suppression_receipt_sha256": _sha(body),
        })
    return windows


def _alert_tools(prior: dict, current: dict,
                 predicate: Callable[[str, str], bool],
                 ) -> tuple[list[str], int]:
    prior_states = prior["tool_states"]
    current_states = current["tool_states"]
    tools = sorted(
        tool for tool in set(prior_states) & set(current_states)
        if predicate(prior_states[tool], current_states[tool]))
    return tools[:MAX_ALERT_TOOLS], max(
        0, len(tools) - MAX_ALERT_TOOLS)


def proof_trend_alerts(snapshots: Any, *,
                       thresholds: Any = None,
                       acknowledgements: Any = None,
                       suppressions: Any = None,
                       tool_ages: Any = None,
                       now: str | None = None,
                       alert_format: str = "json",
                       cap: int = 64,
                       offset: int = 0) -> dict[str, Any]:
    """Alert rules over consecutive hash-bound dashboard snapshots.

    Rules: live count down, stale up, missing up (coverage
    regression, strict thresholds), denominator change (named,
    never silently rebaselined; percentages stay null while a
    denominator is unknown), fixture inflation (fixture up while
    live flat or down), debt-queue growth (not-live count), and
    stale-age breach over caller-supplied current tool ages.
    Every alert carries severity, both evidence snapshot hashes,
    and recomputable delta arithmetic; duplicates by rule +
    evidence hash collapse into one alert with an occurrence
    count. Acknowledgements and quiet-period suppressions mark
    alerts, never delete them. The result is a digest only: no
    external send happens or is claimed. An alert is a signal
    over evidence, not proof of anything by itself.
    """
    if alert_format not in DASHBOARD_FORMATS:
        raise ValueError(
            f"alert_format must be one of {DASHBOARD_FORMATS}, "
            f"got {alert_format!r}")
    cap = _bounded_int(cap, "cap", 1, MAX_ALERT_PAGE)
    offset = _bounded_int(offset, "offset", 0, MAX_ALERTS)
    limits = _alert_thresholds(thresholds)
    moment = _parse_time(now) if now else datetime.now(timezone.utc)
    if not isinstance(snapshots, (list, tuple)) or not snapshots:
        raise ValueError(
            "alerts need at least one dashboard snapshot; pass "
            "the dashboard's snapshot back to trend against")
    if len(snapshots) > MAX_ALERT_SNAPSHOTS:
        raise ValueError(
            f"{len(snapshots)} snapshots exceeds cap "
            f"{MAX_ALERT_SNAPSHOTS}; refused, never windowed "
            "silently into a shorter trend")
    verified = [_verify_dashboard_snapshot(s) for s in snapshots]
    acks = _verify_ack_chain(acknowledgements)
    windows = _alert_suppressions(suppressions, moment)
    ages: dict[str, int] = {}
    if tool_ages is not None:
        if not isinstance(tool_ages, dict) \
                or len(tool_ages) > MAX_SWEEP_TOOLS:
            raise ValueError(
                f"tool_ages must be an object of at most "
                f"{MAX_SWEEP_TOOLS} tools; refused")
        for tool, age in tool_ages.items():
            if age is None:
                continue
            ages[str(tool)] = _bounded_int(
                age, f"tool_ages[{tool}]", 0, MAX_PROOF_AGE_S)

    alerts: dict[str, dict[str, Any]] = {}

    def emit(rule: str, severity: str, summary: str,
             prior: dict | None, current: dict,
             arithmetic: dict[str, Any],
             tools: list[str], tools_truncated: int,
             pair_index: int | None) -> None:
        evidence = {
            "rule": rule,
            "prior_snapshot_sha256": (
                prior["snapshot_sha256"] if prior else None),
            "current_snapshot_sha256":
                current["snapshot_sha256"],
            "arithmetic": {
                k: v for k, v in arithmetic.items()
                if k != "ages_s"},
        }
        evidence_hash = _sha(evidence)
        dedupe_key = _sha({
            "rule": rule, "evidence_sha256": evidence_hash})
        existing = alerts.get(dedupe_key)
        if existing is not None:
            existing["occurrences"] += 1
            existing["pair_indices"].append(pair_index)
            return
        prior_denom = ((prior.get("denominator") or {}).get(
            "tools") if prior else None)
        current_denom = (current.get("denominator") or {}).get(
            "tools")
        alerts[dedupe_key] = {
            "alert_id": dedupe_key,
            "dedupe_key": dedupe_key,
            "rule": rule,
            "severity": severity,
            "summary": summary,
            "evidence_sha256": evidence_hash,
            "evidence": {
                "prior_snapshot_sha256":
                    evidence["prior_snapshot_sha256"],
                "current_snapshot_sha256":
                    evidence["current_snapshot_sha256"],
                "prior_counts_by_state": (
                    prior["counts_by_state"] if prior else None),
                "current_counts_by_state":
                    current["counts_by_state"],
            },
            "delta_arithmetic": arithmetic,
            "denominator": {
                "prior_tools": prior_denom,
                "current_tools": current_denom,
                "delta": (current_denom - prior_denom
                          if isinstance(prior_denom, int)
                          and isinstance(current_denom, int)
                          else None),
                "prior_live_pct": _pct(
                    prior["counts_by_state"]["live"], prior_denom)
                if prior else None,
                "current_live_pct": _pct(
                    current["counts_by_state"]["live"],
                    current_denom),
                "note": "percentages are null while either "
                        "denominator is unknown; a denominator "
                        "change is named, never silently "
                        "rebaselined",
            },
            "tools": tools,
            "tools_truncated": tools_truncated,
            "occurrences": 1,
            "pair_indices": [pair_index],
        }

    def delta_arith(metric: str, prior_value: int,
                    current_value: int, threshold: int,
                    adverse: str) -> dict[str, Any]:
        return {
            "metric": metric,
            "prior": prior_value,
            "current": current_value,
            "delta": current_value - prior_value,
            "threshold": threshold,
            "comparison": (
                f"adverse magnitude {abs(current_value - prior_value)}"
                f" > threshold {threshold} (strict)"),
            "adverse_direction": adverse,
            "recompute": "delta = current - prior from the "
                         "evidence snapshot counts",
        }

    for index in range(1, len(verified)):
        prior, current = verified[index - 1], verified[index]
        pc, cc = prior["counts_by_state"], current["counts_by_state"]
        live_delta = cc["live"] - pc["live"]
        if -live_delta > limits["live_drop"]:
            tools, truncated = _alert_tools(
                prior, current,
                lambda a, b: a == "live" and b != "live")
            emit("coverage_regression_live_down", "critical",
                 f"live proof fell {pc['live']} -> {cc['live']} "
                 f"({live_delta:+d}); fixture proof is not live "
                 "proof and does not offset this",
                 prior, current,
                 delta_arith("live", pc["live"], cc["live"],
                             limits["live_drop"], "down"),
                 tools, truncated, index)
        for state, rule, key in (
                ("stale", "coverage_regression_stale_up",
                 "stale_rise"),
                ("missing", "coverage_regression_missing_up",
                 "missing_rise")):
            rise = cc[state] - pc[state]
            if rise > limits[key]:
                tools, truncated = _alert_tools(
                    prior, current,
                    lambda a, b, s=state: b == s and a != s)
                emit(rule, "high",
                     f"{state} proof rose {pc[state]} -> "
                     f"{cc[state]} ({rise:+d})",
                     prior, current,
                     delta_arith(state, pc[state], cc[state],
                                 limits[key], "up"),
                     tools, truncated, index)
        prior_denom = (prior.get("denominator") or {}).get("tools")
        current_denom = (current.get("denominator") or {}).get(
            "tools")
        prior_fp = (prior.get("denominator") or {}).get(
            "fingerprint_sha256")
        current_fp = (current.get("denominator") or {}).get(
            "fingerprint_sha256")
        denom_moved = (
            prior_denom != current_denom
            or (prior_fp is not None and current_fp is not None
                and prior_fp != current_fp))
        denom_delta = (current_denom - prior_denom
                       if isinstance(prior_denom, int)
                       and isinstance(current_denom, int)
                       else None)
        if denom_moved and (denom_delta is None
                            or abs(denom_delta)
                            > limits["denominator_delta"]
                            or prior_fp != current_fp):
            added = sorted(set(current["tool_states"])
                           - set(prior["tool_states"]))
            removed = sorted(set(prior["tool_states"])
                             - set(current["tool_states"]))
            emit("denominator_changed",
                 "critical" if current_denom is None else "high",
                 f"registry denominator changed "
                 f"{prior_denom} -> {current_denom} "
                 f"({len(added)} tools added, {len(removed)} "
                 "removed); trend percentages across this seam "
                 "are not comparable until rebaselined by name",
                 prior, current,
                 {**delta_arith(
                     "denominator_tools",
                     prior_denom if isinstance(prior_denom, int)
                     else -1,
                     current_denom
                     if isinstance(current_denom, int) else -1,
                     limits["denominator_delta"], "either"),
                  "prior_tools": prior_denom,
                  "current_tools": current_denom,
                  "delta": denom_delta,
                  "prior_fingerprint_sha256": prior_fp,
                  "current_fingerprint_sha256": current_fp,
                  "tools_added": added[:MAX_ALERT_TOOLS],
                  "tools_removed": removed[:MAX_ALERT_TOOLS],
                  "recompute": "denominator read from each "
                               "hash-bound snapshot; -1 in "
                               "prior/current marks unknown"},
                 (added + removed)[:MAX_ALERT_TOOLS],
                 max(0, len(added) + len(removed)
                     - MAX_ALERT_TOOLS),
                 index)
        fixture_rise = cc["fixture"] - pc["fixture"]
        if fixture_rise > limits["fixture_rise"] \
                and live_delta <= 0:
            tools, truncated = _alert_tools(
                prior, current,
                lambda a, b: b == "fixture" and a != "fixture")
            emit("fixture_inflation",
                 "high" if live_delta < 0 else "medium",
                 f"fixture proof rose {pc['fixture']} -> "
                 f"{cc['fixture']} ({fixture_rise:+d}) while "
                 f"live proof moved {live_delta:+d}; fixture "
                 "growth is not live coverage",
                 prior, current,
                 {**delta_arith("fixture", pc["fixture"],
                                cc["fixture"],
                                limits["fixture_rise"], "up"),
                  "live_delta": live_delta,
                  "live_prior": pc["live"],
                  "live_current": cc["live"]},
                 tools, truncated, index)
        prior_debt = sum(pc.values()) - pc["live"]
        current_debt = sum(cc.values()) - cc["live"]
        if current_debt - prior_debt > limits["debt_growth"]:
            tools, truncated = _alert_tools(
                prior, current,
                lambda a, b: a == "live" and b != "live")
            emit("debt_queue_growth", "medium",
                 f"proof debt queue grew {prior_debt} -> "
                 f"{current_debt} "
                 f"({current_debt - prior_debt:+d} not-live "
                 "tools in paydown debt)",
                 prior, current,
                 delta_arith("debt_not_live", prior_debt,
                             current_debt, limits["debt_growth"],
                             "up"),
                 tools, truncated, index)

    current = verified[-1]
    current_denom = (current.get("denominator") or {}).get("tools")
    if current_denom is None:
        emit("denominator_unknown", "medium",
             "current denominator is unknown; coverage "
             "percentages are null and counts cover evidence "
             "rows only, not the registry",
             verified[-2] if len(verified) > 1 else None,
             current,
             {"metric": "denominator_tools", "prior": None,
              "current": None, "delta": None,
              "threshold": limits["denominator_delta"],
              "comparison": "current denominator is null",
              "adverse_direction": "unknown",
              "recompute": "denominator read from the current "
                           "hash-bound snapshot"},
             [], 0, None)
    breaching = sorted(
        tool for tool, age in ages.items()
        if age > limits["stale_age_s"]
        and current["tool_states"].get(tool) != "live")
    if breaching:
        emit("stale_age_breach", "high",
             f"{len(breaching)} tools carry proof older than "
             f"{limits['stale_age_s']}s without fresh live "
             "proof: " + ", ".join(breaching[:8]),
             verified[-2] if len(verified) > 1 else None,
             current,
             {"metric": "stale_age_s",
              "threshold": limits["stale_age_s"],
              "comparison": "age_s > threshold (strict)",
              "adverse_direction": "up",
              "ages_s": {tool: ages[tool]
                         for tool in breaching[:MAX_ALERT_TOOLS]},
              "recompute": "each listed age_s exceeds the "
                           "threshold; ages are caller/dashboard "
                           "evidence, the snapshot binds states"},
             breaching[:MAX_ALERT_TOOLS],
             max(0, len(breaching) - MAX_ALERT_TOOLS), None)

    if len(alerts) > MAX_ALERTS:
        raise ValueError(
            f"{len(alerts)} deduped alerts exceeds cap "
            f"{MAX_ALERTS}; refused, never truncated into a "
            "quieter digest")

    latest_ack: dict[str, dict] = {}
    for receipt in acks:
        latest_ack[receipt["alert_dedupe_key"]] = receipt
    ordered = sorted(
        alerts.values(),
        key=lambda a: (ALERT_SEVERITIES.index(a["severity"]),
                       a["rule"], a["dedupe_key"]))
    for alert in ordered:
        receipt = latest_ack.get(alert["dedupe_key"])
        if receipt is None:
            alert["acknowledgement"] = {
                "status": "unacknowledged", "actor": None,
                "expires_at": None, "receipt_sha256": None}
        else:
            active = _parse_time(receipt["expires_at"]) > moment
            alert["acknowledgement"] = {
                "status": ("acknowledged" if active
                           else "ack_expired"),
                "actor": receipt["actor"],
                "reason": receipt["reason"],
                "acknowledged_at": receipt["acknowledged_at"],
                "expires_at": receipt["expires_at"],
                "receipt_sha256": receipt["receipt_sha256"],
                "note": "acknowledgement is not a fix; the "
                        "alert and its history remain listed",
            }
        matching = [w for w in windows if w["active_now"] and (
            w["alert_dedupe_key"] == alert["dedupe_key"]
            or (w["alert_dedupe_key"] is None
                and w["rule"] in ("*", alert["rule"])))]
        alert["suppression"] = {
            "status": "suppressed" if matching else "not_suppressed",
            "windows": [{
                "actor": w["actor"], "reason": w["reason"],
                "starts_at": w["starts_at"],
                "ends_at": w["ends_at"],
                "suppression_receipt_sha256":
                    w["suppression_receipt_sha256"],
            } for w in matching],
            "note": "a quiet period marks the alert suppressed; "
                    "it deletes nothing",
        }
        alert["status"] = (
            "suppressed" if matching else
            "acknowledged"
            if alert["acknowledgement"]["status"]
            == "acknowledged" else "active")

    selected = ordered[offset:offset + cap]
    truncated = max(0, len(ordered) - offset - len(selected))
    by_severity = {sev: 0 for sev in ALERT_SEVERITIES}
    by_status = {"active": 0, "acknowledged": 0, "suppressed": 0}
    by_rule = {rule: 0 for rule in ALERT_RULES}
    for alert in ordered:
        by_severity[alert["severity"]] += 1
        by_status[alert["status"]] += 1
        by_rule[alert["rule"]] += 1
    live_pct = _pct(current["counts_by_state"]["live"],
                    current_denom)
    if not ordered:
        plain = ("No proof trend alerts: live, stale, missing, "
                 "fixture, debt, denominator, and stale-age "
                 "rules all stayed within their strict "
                 "thresholds over the supplied snapshots. "
                 "That is a signal over evidence, not proof.")
    else:
        plain = (
            f"{len(ordered)} proof trend alert(s): "
            f"{by_status['active']} active, "
            f"{by_status['acknowledged']} acknowledged (not "
            f"fixed), {by_status['suppressed']} suppressed by "
            "a receipted quiet period. Worst first: "
            + "; ".join(
                f"[{a['severity']}] {a['summary']}"
                for a in ordered[:3])
            + ". Fixture proof is never live proof, an "
              "acknowledgement is never a fix, and an alert is "
              "never proof.")
    digest: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "alerts", "format": ALERT_FORMAT,
        "checked_at": moment.isoformat(),
        "delivery": "digest_only_no_external_send",
        "snapshot_count": len(verified),
        "trend_available": len(verified) > 1,
        "trend_note": (
            None if len(verified) > 1 else
            "one snapshot only: regression rules need a prior "
            "snapshot; denominator and stale-age rules still ran"),
        "snapshot_hashes": [s["snapshot_sha256"]
                            for s in verified],
        "thresholds": limits,
        "threshold_semantics": "strict exclusive bounds: a "
                               "rule fires only when the "
                               "adverse magnitude exceeds its "
                               "threshold",
        "current_counts_by_state": current["counts_by_state"],
        "coverage": {
            "live": {"numerator":
                     current["counts_by_state"]["live"],
                     "denominator": current_denom,
                     "pct": live_pct},
            "fixture": {"numerator":
                        current["counts_by_state"]["fixture"],
                        "denominator": current_denom,
                        "pct": _pct(
                            current["counts_by_state"]["fixture"],
                            current_denom),
                        "note": "fixture is never live coverage"},
        },
        "alerts_total": len(ordered),
        "alerts_by_severity": by_severity,
        "alerts_by_status": by_status,
        "alerts_by_rule": by_rule,
        "alerts": selected,
        "offset": offset, "cap": cap,
        "selected": len(selected), "truncated": truncated,
        "next_offset": (offset + len(selected)
                        if truncated else None),
        "acknowledgements": {
            "receipts": len(acks),
            "chain_valid": True,
            "chain_head_sha256": (
                acks[-1]["receipt_sha256"] if acks else "genesis"),
            "history": acks,
            "note": "ack receipts are hash-chained and never "
                    "delete alert history; expired acks return "
                    "alerts to active",
        },
        "suppressions": windows,
        "plain_summary": plain,
        "honesty": "alerts are regression signals over "
                   "hash-bound dashboard snapshots, not proof; "
                   "fixture growth is never live coverage; "
                   "acknowledgement is never a fix; suppression "
                   "is a receipted quiet period, never deletion; "
                   "this digest is returned only — no external "
                   "send happens or is claimed",
    }
    digest["digest_receipt_sha256"] = _sha({
        "snapshot_hashes": digest["snapshot_hashes"],
        "thresholds": limits,
        "alerts": [{"dedupe_key": a["dedupe_key"],
                    "rule": a["rule"], "severity": a["severity"],
                    "status": a["status"],
                    "occurrences": a["occurrences"]}
                   for a in ordered],
        "ack_chain_head": digest["acknowledgements"][
            "chain_head_sha256"],
        "suppression_receipts": [
            w["suppression_receipt_sha256"] for w in windows],
    })
    if alert_format != "json":
        rendered = render_proof_alerts(digest, alert_format)
        digest["rendered"] = {
            "format": alert_format, "content": rendered,
            "bytes": len(rendered.encode()),
            "sha256": hashlib.sha256(
                rendered.encode()).hexdigest(),
        }
    else:
        digest["rendered"] = None
    return digest


def render_proof_alerts(digest: dict[str, Any],
                        alert_format: str) -> str:
    """Deterministic escaped alert digest rendering.

    Same digest in, same bytes out; every interpolated name is
    escaped for the target format and an over-cap rendering is
    refused rather than truncated mid-table. The rendering is
    a digest for the caller to carry; it sends nothing.
    """
    if alert_format not in ("markdown", "html", "ascii"):
        raise ValueError(
            f"render format must be markdown, html, or ascii, "
            f"got {alert_format!r}")
    alerts = digest["alerts"]
    live = digest["coverage"]["live"]
    live_text = ("unknown (denominator unknown; percentage "
                 "null)" if live["pct"] is None
                 else f"{live['pct']:.2f}%")
    if alert_format == "markdown":
        lines = [
            "# Proof trend alerts (digest only, not sent)", "",
            f"- {_md_escape(digest['plain_summary'])}",
            f"- Live coverage: {live['numerator']} tools "
            f"({live_text}); fixture "
            f"{digest['coverage']['fixture']['numerator']} "
            "(never counted live)",
            f"- Receipt: `{digest['digest_receipt_sha256']}`",
            "", "| Severity | Rule | Status | Alert |",
            "| --- | --- | --- | --- |",
        ]
        lines += [
            f"| {a['severity']} | {_md_escape(a['rule'])} | "
            f"{a['status']} | {_md_escape(a['summary'])} |"
            for a in alerts]
        if digest["truncated"]:
            lines.append(
                f"\n_{digest['truncated']} more alerts not "
                "rendered; page with offset._")
        lines += ["", f"_{_md_escape(digest['honesty'])}_"]
        rendered = "\n".join(lines) + "\n"
    elif alert_format == "html":
        esc = html.escape
        rows = "".join(
            f"<tr><td>{esc(a['severity'])}</td>"
            f"<td>{esc(a['rule'])}</td><td>{esc(a['status'])}"
            f"</td><td>{esc(a['summary'])}</td></tr>"
            for a in alerts)
        note = (f"<p>{digest['truncated']} more alerts not "
                "rendered; page with offset.</p>"
                if digest["truncated"] else "")
        rendered = (
            "<section class=\"proof-trend-alerts\">"
            "<h1>Proof trend alerts (digest only, not sent)</h1>"
            f"<p>{esc(digest['plain_summary'])}</p>"
            f"<p>Live coverage: {live['numerator']} tools "
            f"({esc(live_text)}); fixture "
            f"{digest['coverage']['fixture']['numerator']} "
            "(never counted live)</p>"
            f"<p>Receipt: <code>"
            f"{esc(digest['digest_receipt_sha256'])}</code></p>"
            "<table><thead><tr><th>Severity</th><th>Rule</th>"
            "<th>Status</th><th>Alert</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>{note}"
            f"<p>{esc(digest['honesty'])}</p></section>\n")
    else:
        lines = [
            "Proof trend alerts (digest only, not sent)",
            _ascii_text(digest["plain_summary"]),
            f"Live coverage: {live['numerator']} tools "
            f"({live_text}); fixture "
            f"{digest['coverage']['fixture']['numerator']} "
            "(never counted live)",
            f"Receipt: {digest['digest_receipt_sha256']}", "",
        ]
        lines += [
            f"  [{a['severity']}] {_ascii_text(a['rule'])} "
            f"({a['status']}): {_ascii_text(a['summary'])}"
            for a in alerts]
        if digest["truncated"]:
            lines.append(
                f"  ... {digest['truncated']} more alerts not "
                "rendered; page with offset")
        lines += ["", _ascii_text(digest["honesty"])]
        rendered = "\n".join(lines) + "\n"
    if len(rendered.encode()) > MAX_DASHBOARD_RENDER_BYTES:
        raise ValueError(
            f"alert digest rendering {len(rendered.encode())} "
            f"bytes exceeds cap {MAX_DASHBOARD_RENDER_BYTES}; "
            "refused, never truncated mid-table")
    return rendered


# ------------------------------------------------------------------
# Proof alert delivery / escalation successor (stacked on alerts).
#
# The alerts slice returns a digest only.  This slice turns a
# hash-verified digest into authorized delivery envelopes for
# allowlisted channels and, only through an operator-injected
# sender seam, attempts delivery.  The organ itself holds no
# credential, opens no socket and sends nothing: no sender, a
# raising sender or an unlabelled sender result is a named
# rung-down, and a fixture sender is labelled fixture, never live.
# Acknowledged and suppressed alerts are not delivered (an ack
# pauses delivery until it expires; it is still not a fix), and
# unacknowledged critical/high alerts escalate through explicit
# age tiers to wider allowlisted channels.  Every attempt —
# delivered, failed, blocked, rung-down or duplicate-skipped — is
# a hash-chained receipt; a delivered envelope is never re-sent.
# ------------------------------------------------------------------

ALERT_DELIVERY_FORMAT = (
    "verification-fabric-proof-alert-delivery/1")
ALERT_DELIVERY_RECEIPT_FORMAT = (
    "verification-fabric-proof-alert-delivery-receipt/1")
ALERT_CHANNEL_KINDS = ("team_chat", "email", "webhook_digest",
                       "incident_queue")
MAX_ALERT_CHANNELS = 16
MAX_ALERT_ESCALATION_TIERS = 8
MAX_ALERT_DELIVERY_RECEIPTS = 1024
MAX_ALERT_ENVELOPES = 1024
_ALERT_CHANNEL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")


def _strict_bool(value: Any, name: str) -> bool:
    if type(value) is not bool:
        raise ValueError(
            f"{name} must be a strict bool, got {value!r}; "
            "truthy values never authorize delivery")
    return value


def _verify_alert_digest(digest: Any) -> dict[str, Any]:
    """Recompute a digest receipt; truncated/tampered is refused."""
    if not isinstance(digest, dict) \
            or digest.get("format") != ALERT_FORMAT \
            or digest.get("ok") is not True:
        raise ValueError(
            f"delivery needs a {ALERT_FORMAT} digest object")
    alerts = digest.get("alerts")
    if not isinstance(alerts, list) \
            or digest.get("alerts_total") != len(alerts) \
            or digest.get("truncated") not in (0, None):
        raise ValueError(
            "delivery refuses a truncated alert digest: page "
            "the full deduped set (alerts_total must equal the "
            "alerts carried) so no alert is silently undelivered")
    for alert in alerts:
        if not isinstance(alert, dict) \
                or not _is_hash(alert.get("dedupe_key")) \
                or not _is_hash(alert.get("evidence_sha256")) \
                or alert.get("rule") not in ALERT_RULES \
                or alert.get("severity") not in ALERT_SEVERITIES \
                or alert.get("status") not in (
                    "active", "acknowledged", "suppressed"):
            raise ValueError(
                "digest alert is malformed; delivery refused")
    expected = _sha({
        "snapshot_hashes": digest.get("snapshot_hashes"),
        "thresholds": digest.get("thresholds"),
        "alerts": [{"dedupe_key": a["dedupe_key"],
                    "rule": a["rule"],
                    "severity": a["severity"],
                    "status": a["status"],
                    "occurrences": a.get("occurrences")}
                   for a in alerts],
        "ack_chain_head": (digest.get("acknowledgements") or {}
                           ).get("chain_head_sha256"),
        "suppression_receipts": [
            w.get("suppression_receipt_sha256")
            for w in digest.get("suppressions") or []],
    })
    if digest.get("digest_receipt_sha256") != expected:
        raise ValueError(
            "digest receipt hash mismatch; a tampered alert "
            "digest is never delivered")
    return digest


def _delivery_policy(policy: Any) -> dict[str, Any]:
    """Validate an allowlist policy; unknown keys are refused."""
    if not isinstance(policy, dict):
        raise ValueError(
            "delivery policy must be an object naming "
            "allowlisted channels")
    unknown = set(policy) - {"channels", "escalation_tiers",
                             "min_severity"}
    if unknown:
        raise ValueError(
            f"unknown delivery policy keys {sorted(unknown)}; "
            "refused, a typo must not widen delivery")
    raw_channels = policy.get("channels")
    if not isinstance(raw_channels, list) \
            or not raw_channels \
            or len(raw_channels) > MAX_ALERT_CHANNELS:
        raise ValueError(
            f"policy channels must be 1..{MAX_ALERT_CHANNELS} "
            "allowlisted channel objects")
    channels: dict[str, dict[str, Any]] = {}
    for raw in raw_channels:
        if not isinstance(raw, dict) or set(raw) - {
                "channel_id", "kind", "target_ref",
                "severities", "enabled"}:
            raise ValueError(
                "channel must name channel_id/kind/target_ref "
                "and optionally severities/enabled only")
        channel_id = raw.get("channel_id")
        if not isinstance(channel_id, str) \
                or not _ALERT_CHANNEL_ID.fullmatch(channel_id):
            raise ValueError(
                f"channel_id {channel_id!r} invalid")
        if channel_id in channels:
            raise ValueError(
                f"duplicate channel_id {channel_id!r} refused")
        if raw.get("kind") not in ALERT_CHANNEL_KINDS:
            raise ValueError(
                f"channel {channel_id} kind must be one of "
                f"{ALERT_CHANNEL_KINDS}")
        target = raw.get("target_ref")
        if not isinstance(target, str) \
                or not target.strip() or len(target) > 256:
            raise ValueError(
                f"channel {channel_id} target_ref must be a "
                "1..256 character opaque reference")
        severities = raw.get("severities",
                             list(ALERT_SEVERITIES))
        if not isinstance(severities, list) or not severities \
                or any(s not in ALERT_SEVERITIES
                       for s in severities) \
                or len(set(severities)) != len(severities):
            raise ValueError(
                f"channel {channel_id} severities invalid")
        enabled = raw.get("enabled", True)
        _strict_bool(enabled, f"channel {channel_id} enabled")
        channels[channel_id] = {
            "channel_id": channel_id, "kind": raw["kind"],
            "target_ref": target,
            "target_ref_sha256": hashlib.sha256(
                target.encode()).hexdigest(),
            "severities": list(severities),
            "enabled": enabled}
    min_severity = policy.get("min_severity", "low")
    if min_severity not in ALERT_SEVERITIES:
        raise ValueError("min_severity invalid")
    raw_tiers = policy.get("escalation_tiers") or []
    if not isinstance(raw_tiers, list) \
            or len(raw_tiers) > MAX_ALERT_ESCALATION_TIERS:
        raise ValueError(
            f"escalation_tiers must be at most "
            f"{MAX_ALERT_ESCALATION_TIERS} tiers")
    tiers = []
    previous_after = -1
    for index, raw in enumerate(raw_tiers):
        if not isinstance(raw, dict) or set(raw) - {
                "level", "after_s", "channel_ids",
                "severities"}:
            raise ValueError("escalation tier keys invalid")
        if raw.get("level") != index + 1:
            raise ValueError(
                "escalation tier levels must be sequential "
                "from 1; a skipped level is refused")
        after = _bounded_int(raw.get("after_s"),
                             "tier after_s", 0,
                             MAX_PROOF_AGE_S)
        if after <= previous_after:
            raise ValueError(
                "escalation tier after_s must strictly "
                "increase; an out-of-order tier is refused")
        previous_after = after
        channel_ids = raw.get("channel_ids")
        if not isinstance(channel_ids, list) \
                or not channel_ids \
                or any(c not in channels
                       for c in channel_ids) \
                or len(set(channel_ids)) != len(channel_ids):
            raise ValueError(
                "tier channel_ids must name allowlisted "
                "channels only; escalation never invents a "
                "destination")
        severities = raw.get(
            "severities", ["critical", "high"])
        if not isinstance(severities, list) or not severities \
                or any(s not in ALERT_SEVERITIES
                       for s in severities):
            raise ValueError("tier severities invalid")
        tiers.append({"level": index + 1, "after_s": after,
                      "channel_ids": list(channel_ids),
                      "severities": list(severities)})
    return {"channels": channels, "tiers": tiers,
            "min_severity": min_severity}


def _verify_delivery_chain(receipts: Any) -> list[dict]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) \
            or len(receipts) > MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            f"delivery receipts must be a list of at most "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused, never "
            "truncated into a shorter history")
    prev = "genesis"
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict) \
                or receipt.get("format") \
                != ALERT_DELIVERY_RECEIPT_FORMAT \
                or receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or not _is_hash(receipt.get("envelope_sha256")):
            raise ValueError(
                f"delivery chain broken at receipt {index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"delivery receipt {index} hash mismatch; "
                "tampered delivery history is refused")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def verify_alert_delivery_chain(receipts: Any) -> dict[str, Any]:
    """Public chain check: valid, or the first broken receipt."""
    try:
        chain = _verify_delivery_chain(receipts)
    except ValueError as exc:
        return {"valid": False, "broken": str(exc),
                "receipts": 0, "chain_head_sha256": None}
    return {"valid": True, "broken": None,
            "receipts": len(chain),
            "chain_head_sha256": (
                chain[-1]["receipt_sha256"] if chain
                else "genesis")}


def plan_alert_delivery(digest: Any, policy: Any, *,
                        prior_receipts: Any = None,
                        alert_first_seen: Any = None,
                        now: str | None = None,
                        ) -> dict[str, Any]:
    """Plan envelopes + escalation; sends nothing.

    Only active alerts at or above ``min_severity`` get a level-0
    envelope per enabled allowlisted channel accepting their
    severity.  An unacknowledged alert whose first-seen age
    reaches a tier also gets that tier's channels at that level
    (highest due tier only, so escalation widens once per age
    band, never spams every tier).  Age unknown (no first-seen
    entry) is named and escalates nothing.  Acknowledged alerts
    are listed as delivery-paused — ack is not a fix — and
    suppressed alerts stay quiet; both return when their window
    ends because the next digest marks them active again.
    Envelopes already delivered in the prior chain are marked
    duplicate and will not be re-sent.
    """
    digest = _verify_alert_digest(digest)
    parsed = _delivery_policy(policy)
    chain = _verify_delivery_chain(prior_receipts)
    moment = _parse_time(now) if now else datetime.now(
        timezone.utc)
    first_seen: dict[str, datetime] = {}
    if alert_first_seen is not None:
        if not isinstance(alert_first_seen, dict) \
                or len(alert_first_seen) > MAX_ALERTS:
            raise ValueError(
                "alert_first_seen must map dedupe_key to an "
                "ISO timestamp")
        for key, value in alert_first_seen.items():
            if not _is_hash(key):
                raise ValueError(
                    "alert_first_seen keys must be dedupe "
                    "hashes")
            seen = _parse_time(value)
            if seen > moment:
                raise ValueError(
                    "alert_first_seen in the future is refused")
            first_seen[key] = seen
    delivered = {r["envelope_sha256"] for r in chain
                 if r.get("status") in (
                     "delivered_live", "delivered_fixture")}
    attempts: dict[str, int] = {}
    for receipt in chain:
        attempts[receipt["envelope_sha256"]] = attempts.get(
            receipt["envelope_sha256"], 0) + 1
    min_index = ALERT_SEVERITIES.index(parsed["min_severity"])
    envelopes: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for alert in digest["alerts"]:
        base = {"dedupe_key": alert["dedupe_key"],
                "rule": alert["rule"],
                "severity": alert["severity"],
                "status": alert["status"]}
        if alert["status"] != "active":
            decisions.append({**base, "decision": (
                "paused_acknowledged_not_fixed"
                if alert["status"] == "acknowledged"
                else "quiet_suppressed"),
                "escalation_level": 0, "age_s": None})
            continue
        if ALERT_SEVERITIES.index(alert["severity"]) > min_index:
            decisions.append({**base,
                              "decision": "below_min_severity",
                              "escalation_level": 0,
                              "age_s": None})
            continue
        seen = first_seen.get(alert["dedupe_key"])
        age_s = (int((moment - seen).total_seconds())
                 if seen else None)
        due = [t for t in parsed["tiers"]
               if alert["severity"] in t["severities"]
               and age_s is not None
               and age_s >= t["after_s"]]
        level = due[-1]["level"] if due else 0
        channel_ids = [c["channel_id"]
                       for c in parsed["channels"].values()
                       if c["enabled"]
                       and alert["severity"]
                       in c["severities"]]
        if due:
            for channel_id in due[-1]["channel_ids"]:
                if channel_id not in channel_ids:
                    channel_ids.append(channel_id)
        decisions.append({**base, "decision": "deliver",
                          "escalation_level": level,
                          "age_s": age_s,
                          "age_unknown": age_s is None,
                          "channel_ids": channel_ids})
        for channel_id in channel_ids:
            channel = parsed["channels"][channel_id]
            if not channel["enabled"]:
                continue
            envelope_body = {
                "format": ALERT_DELIVERY_FORMAT,
                "digest_receipt_sha256":
                    digest["digest_receipt_sha256"],
                "alert_dedupe_key": alert["dedupe_key"],
                "evidence_sha256": alert["evidence_sha256"],
                "rule": alert["rule"],
                "severity": alert["severity"],
                "summary": str(alert.get("summary")
                               or "")[:500],
                "channel_id": channel_id,
                "channel_kind": channel["kind"],
                "target_ref_sha256":
                    channel["target_ref_sha256"],
                "escalation_level": level,
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True,
            }
            envelope_sha = _sha(envelope_body)
            envelopes.append({
                **envelope_body,
                "envelope_sha256": envelope_sha,
                # The opaque target rides only in the envelope
                # handed to the injected sender; receipts bind
                # its hash, never the target itself.
                "target_ref": channel["target_ref"],
                "duplicate_of_delivered":
                    envelope_sha in delivered,
                "prior_attempts":
                    attempts.get(envelope_sha, 0),
            })
    if len(envelopes) > MAX_ALERT_ENVELOPES:
        raise ValueError(
            f"{len(envelopes)} envelopes exceeds cap "
            f"{MAX_ALERT_ENVELOPES}; refused, never truncated "
            "into a quieter delivery")
    escalated = [d for d in decisions
                 if d.get("escalation_level", 0) > 0]
    plan: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_plan",
        "format": ALERT_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "digest_receipt_sha256":
            digest["digest_receipt_sha256"],
        "delivery": "planned_only_no_external_send",
        "channels": [{
            "channel_id": c["channel_id"],
            "kind": c["kind"],
            "target_ref_sha256": c["target_ref_sha256"],
            "severities": c["severities"],
            "enabled": c["enabled"]}
            for c in parsed["channels"].values()],
        "escalation_tiers": parsed["tiers"],
        "min_severity": parsed["min_severity"],
        "decisions": decisions,
        "envelopes": envelopes,
        "envelopes_total": len(envelopes),
        "duplicates": sum(
            1 for e in envelopes
            if e["duplicate_of_delivered"]),
        "escalated_alerts": len(escalated),
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else "genesis"),
        "plain_summary": (
            f"{len(envelopes)} delivery envelope(s) planned "
            f"for {sum(1 for d in decisions if d['decision'] == 'deliver')} "
            f"active alert(s), {len(escalated)} escalated; "
            "acknowledged alerts are paused, not fixed; "
            "nothing has been sent."),
        "honesty": "planning sends nothing; delivery exists "
                   "only through an operator-injected sender, "
                   "fixture delivery is never live, and an "
                   "acknowledgement is never a fix",
    }
    plan["plan_receipt_sha256"] = _sha({
        "digest": plan["digest_receipt_sha256"],
        "envelopes": [e["envelope_sha256"]
                      for e in envelopes],
        "decisions": decisions,
        "chain_head": plan["chain_head_sha256"]})
    return plan


def deliver_alert_digest(digest: Any, policy: Any, *,
                         authorized: bool = False,
                         external_authorized: bool = False,
                         sender: Any = None,
                         prior_receipts: Any = None,
                         alert_first_seen: Any = None,
                         now: str | None = None,
                         ) -> dict[str, Any]:
    """Attempt delivery through the injected sender seam only.

    Strict-bool ``authorized`` and ``external_authorized`` are
    both required before the sender is touched.  The sender
    receives one envelope and must return ``{"status":
    "delivered"|"failed", "evidence_label": "live"|"fixture"}``;
    fixture delivery is reported as fixture, never live.  No
    sender, a raising sender or an invalid result is a named
    rung-down per envelope — never a claimed send.  Already
    delivered envelopes are duplicate-skipped without calling
    the sender.  Every outcome appends a hash-chained receipt.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    if sender is not None and not callable(sender):
        raise ValueError("sender must be a callable or None")
    plan = plan_alert_delivery(
        digest, policy, prior_receipts=prior_receipts,
        alert_first_seen=alert_first_seen, now=now)
    chain = _verify_delivery_chain(prior_receipts)
    moment = _parse_time(now) if now else datetime.now(
        timezone.utc)
    receipts = list(chain)
    outcomes: list[dict[str, Any]] = []

    def record(envelope: dict, status: str, detail: str,
               evidence_label: Any = None,
               provider_ref: Any = None) -> None:
        body = {
            "format": ALERT_DELIVERY_RECEIPT_FORMAT,
            "seq": len(receipts) + 1,
            "envelope_sha256": envelope["envelope_sha256"],
            "digest_receipt_sha256":
                envelope["digest_receipt_sha256"],
            "alert_dedupe_key": envelope["alert_dedupe_key"],
            "channel_id": envelope["channel_id"],
            "channel_kind": envelope["channel_kind"],
            "target_ref_sha256":
                envelope["target_ref_sha256"],
            "escalation_level": envelope["escalation_level"],
            "status": status, "detail": detail[:500],
            "evidence_label": evidence_label,
            "live": status == "delivered_live",
            "provider_ref": (str(provider_ref)[:256]
                             if provider_ref else None),
            "attempted_at": moment.isoformat(),
            "prev_receipt_sha256": (
                receipts[-1]["receipt_sha256"] if receipts
                else "genesis"),
        }
        receipt = {**body, "receipt_sha256": _sha(body)}
        receipts.append(receipt)
        outcomes.append({
            "envelope_sha256": envelope["envelope_sha256"],
            "channel_id": envelope["channel_id"],
            "alert_dedupe_key": envelope["alert_dedupe_key"],
            "escalation_level": envelope["escalation_level"],
            "status": status, "detail": detail,
            "evidence_label": evidence_label,
            "receipt_sha256": receipt["receipt_sha256"]})

    for envelope in plan["envelopes"]:
        if envelope["duplicate_of_delivered"]:
            record(envelope, "duplicate_skipped",
                   "envelope already delivered in the prior "
                   "chain; sender not called again")
            continue
        if authorized is not True:
            record(envelope, "blocked_unauthorized",
                   "delivery requires authorized to be "
                   "exactly True; sender not called")
            continue
        if external_authorized is not True:
            record(envelope,
                   "blocked_external_authorization_required",
                   "external delivery requires "
                   "external_authorized to be exactly True; "
                   "sender not called")
            continue
        if sender is None:
            record(envelope, "rung_down_no_sender_injected",
                   "no sender injected: delivery rung is "
                   "down, nothing was sent and nothing is "
                   "claimed sent")
            continue
        try:
            result = sender(dict(envelope))
        except Exception as exc:  # named rung-down, never fake
            record(envelope, "rung_down_sender_exception",
                   f"sender raised {type(exc).__name__}: "
                   f"{exc}; nothing is claimed sent")
            continue
        if not isinstance(result, dict) \
                or result.get("status") not in (
                    "delivered", "failed") \
                or result.get("evidence_label") not in (
                    "live", "fixture"):
            record(envelope, "rung_down_sender_result_invalid",
                   "sender result must name status "
                   "delivered|failed and evidence_label "
                   "live|fixture; nothing is claimed sent")
            continue
        label = result["evidence_label"]
        if result["status"] == "failed":
            record(envelope, "failed",
                   str(result.get("detail")
                       or "sender reported failure"),
                   evidence_label=label,
                   provider_ref=result.get("provider_ref"))
        else:
            record(envelope,
                   "delivered_live" if label == "live"
                   else "delivered_fixture",
                   str(result.get("detail")
                       or "sender reported delivery")
                   + ("; fixture delivery is not live "
                      "delivery" if label == "fixture"
                      else ""),
                   evidence_label=label,
                   provider_ref=result.get("provider_ref"))
    if len(receipts) > MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "delivery chain would exceed cap "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
    delivered_live = counts.get("delivered_live", 0)
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_deliver",
        "format": ALERT_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "digest_receipt_sha256":
            plan["digest_receipt_sha256"],
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "authorized": authorized,
        "external_authorized": external_authorized,
        "sender_injected": sender is not None,
        "delivery": (
            "delivered_live_via_injected_sender"
            if delivered_live else
            "no_live_delivery_claimed"),
        "live_deliveries": delivered_live,
        "fixture_deliveries": counts.get(
            "delivered_fixture", 0),
        "outcome_counts": counts,
        "outcomes": outcomes,
        "decisions": plan["decisions"],
        "escalated_alerts": plan["escalated_alerts"],
        "receipts": receipts,
        "chain_head_sha256": (
            receipts[-1]["receipt_sha256"] if receipts
            else "genesis"),
        "plain_summary": (
            f"alert delivery: {counts or 'no envelopes'}; "
            f"{plan['escalated_alerts']} alert(s) escalated; "
            "acknowledged is paused, never fixed; fixture "
            "is never live."),
        "honesty": "the organ sends nothing itself; live "
                   "delivery is claimed only for a sender "
                   "result labelled live, fixture delivery "
                   "stays fixture, and blocked/rung-down "
                   "envelopes were not sent",
    }
    report["report_receipt_sha256"] = _sha({
        "plan": report["plan_receipt_sha256"],
        "outcomes": outcomes,
        "chain_head": report["chain_head_sha256"]})
    return report


# ------------------------------------------------------------------
# Proof alert delivery audit successor (stacked on delivery).
#
# Read-only audit over a hash-verified digest, the allowlist
# policy and the hash-chained delivery receipts.  The audit
# recomputes the chain instead of trusting it, re-derives the
# expected envelopes/escalation from digest+policy+age, and
# reports a closed finding vocabulary: fixture-as-live and
# delivered-while-acknowledged are critical, an ack is never a
# fix, and partial/failed/dead-letter incompleteness is named
# per envelope.  Secret-shaped values anywhere in the evidence
# refuse the audit without echo.  The audit sends nothing,
# appends nothing and mints no authority: its receipt is an
# unkeyed hash over the findings, and the verify action
# recomputes it, refusing forged authority claims.
# ------------------------------------------------------------------

ALERT_DELIVERY_AUDIT_FORMAT = (
    "verification-fabric-proof-alert-delivery-audit/1")
ALERT_DELIVERY_STATUSES = (
    "delivered_live", "delivered_fixture", "handed_off",
    "received", "nacked", "failed", "suppressed_cooldown",
    "blocked_unauthorized",
    "blocked_external_authorization_required",
    "rung_down_no_sender_injected",
    "rung_down_sender_exception",
    "rung_down_sender_result_invalid",
    "duplicate_skipped", "dead_letter")
_DELIVERY_ATTEMPT_STATUSES = frozenset({
    "delivered_live", "delivered_fixture", "handed_off",
    "received", "nacked", "failed",
    "rung_down_sender_exception",
    "rung_down_sender_result_invalid"})
_DELIVERY_DELIVERED_STATUSES = frozenset({
    "delivered_live", "delivered_fixture"})
# Closed finding vocabulary: code -> severity.  A finding code
# outside this map, or with a different severity, is forged.
ALERT_DELIVERY_AUDIT_FINDINGS = {
    "chain_format_invalid": "critical",
    "chain_seq_gap": "critical",
    "chain_prev_mismatch": "critical",
    "chain_hash_mismatch": "critical",
    "fixture_as_live": "critical",
    "live_flag_inconsistent": "critical",
    "evidence_label_inconsistent": "critical",
    "delivered_while_acknowledged": "critical",
    "ack_counted_as_fixed": "critical",
    "duplicate_delivery": "critical",
    "channel_not_allowlisted": "critical",
    "ack_chain_broken": "critical",
    "digest_receipt_mismatch": "high",
    "envelope_not_in_plan": "high",
    "channel_kind_mismatch": "high",
    "target_ref_hash_mismatch": "high",
    "disabled_channel_delivered": "high",
    "severity_not_accepted_by_channel": "high",
    "suppressed_delivered": "high",
    "escalation_tier_mismatch": "high",
    "escalation_channel_missing": "high",
    "missing_receipt_for_envelope": "high",
    "dead_letter_missing": "high",
    "unknown_delivery_status": "high",
    "receipt_time_future": "high",
    "partial_delivery": "medium",
    "incomplete_delivery": "medium",
    "cooldown_violation": "medium",
    "age_unknown_escalated": "medium",
    "receipt_time_regression": "medium",
    "receipt_time_invalid": "medium",
    "below_min_severity_delivered": "medium",
    "provider_ref_missing": "low",
}
MAX_AUDIT_COOLDOWN_S = 604_800
MAX_AUDIT_DEAD_LETTER_AFTER = 64
_SECRET_SHAPED = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"[Bb]earer\s+[A-Za-z0-9._-]{16,}|"
    r"(?i:password|passwd|api[_-]?key|secret|token)"
    r"\s*[:=]\s*\S{8,})")


def _refuse_secret_shaped(value: Any, where: str) -> None:
    """Secret-shaped evidence refuses, value never echoed."""
    if isinstance(value, str):
        if _SECRET_SHAPED.search(value):
            raise ValueError(
                f"secret-shaped value in {where}; audit "
                "refused and the value is not echoed")
    elif isinstance(value, dict):
        for key, item in value.items():
            _refuse_secret_shaped(key, where)
            _refuse_secret_shaped(item, where)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _refuse_secret_shaped(item, where)


def _audit_finding(findings: list, code: str, *,
                   seq: Any = None, envelope: Any = None,
                   channel: Any = None, dedupe: Any = None,
                   detail: str = "") -> None:
    findings.append({
        "code": code,
        "severity": ALERT_DELIVERY_AUDIT_FINDINGS[code],
        "seq": seq if isinstance(seq, int)
        and not isinstance(seq, bool) else None,
        "envelope_sha256": envelope if _is_hash(envelope)
        else None,
        # Only allowlist-shaped channel ids are echoed; a
        # hostile channel string is named, never rendered.
        "channel_id": channel if isinstance(channel, str)
        and _ALERT_CHANNEL_ID.fullmatch(channel) else None,
        "alert_dedupe_key": dedupe if _is_hash(dedupe)
        else None,
        "detail": detail[:300]})


def audit_alert_delivery(digest: Any, policy: Any,
                         receipts: Any, *,
                         acknowledgements: Any = None,
                         suppressions: Any = None,
                         alert_first_seen: Any = None,
                         now: str | None = None,
                         cooldown_s: int = 3600,
                         dead_letter_after: int = 3,
                         audit_format: str = "json",
                         ) -> dict[str, Any]:
    """Audit delivery/escalation receipts; sends nothing.

    Recomputes every receipt hash and chain link (a broken
    chain is a finding, not a silent pass), re-derives the
    expected envelopes and escalation tiers from the verified
    digest + allowlist policy + first-seen ages, and checks
    ack-not-fixed, fixture-never-live, channel allowlist,
    dedupe/cooldown and partial/failed/dead-letter
    completeness per envelope.
    """
    if audit_format not in ("json", "markdown", "html",
                            "ascii"):
        raise ValueError(
            "audit_format must be json, markdown, html, or "
            f"ascii, got {audit_format!r}")
    cooldown_s = _bounded_int(
        cooldown_s, "audit_cooldown_s", 0, MAX_AUDIT_COOLDOWN_S)
    dead_letter_after = _bounded_int(
        dead_letter_after, "audit_dead_letter_after", 1,
        MAX_AUDIT_DEAD_LETTER_AFTER)
    _refuse_secret_shaped(receipts, "delivery receipts")
    _refuse_secret_shaped(policy, "delivery policy")
    digest = _verify_alert_digest(digest)
    parsed = _delivery_policy(policy)
    if receipts is None:
        receipts = []
    if not isinstance(receipts, list) \
            or len(receipts) > MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "delivery receipts must be a list of at most "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused, never "
            "truncated into a shorter history")
    moment = _parse_time(now) if now else datetime.now(
        timezone.utc)
    # Expected envelopes from digest+policy+age alone; prior
    # receipts are the evidence under audit, never an input
    # that can excuse itself.
    plan = plan_alert_delivery(
        digest, policy, alert_first_seen=alert_first_seen,
        now=moment.isoformat())
    expected = {e["envelope_sha256"]: e
                for e in plan["envelopes"]}
    decisions = {d["dedupe_key"]: d
                 for d in plan["decisions"]}
    alerts = {a["dedupe_key"]: a for a in digest["alerts"]}
    findings: list[dict[str, Any]] = []
    try:
        acks = _verify_ack_chain(acknowledgements)
    except ValueError:
        acks = []
        _audit_finding(
            findings, "ack_chain_broken",
            detail="acknowledgement chain does not recompute; "
                   "ack state cannot be trusted")
    try:
        windows = _alert_suppressions(suppressions, moment)
    except ValueError:
        windows = []
        _audit_finding(
            findings, "ack_chain_broken",
            detail="suppression receipts do not validate; "
                   "quiet-period state cannot be trusted")
    prev = "genesis"
    prev_time = None
    by_envelope: dict[str, list[dict]] = {}
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict):
            _audit_finding(findings, "chain_format_invalid",
                           seq=index + 1,
                           detail="receipt is not an object")
            continue
        seq = receipt.get("seq")
        env = receipt.get("envelope_sha256")
        channel = receipt.get("channel_id")
        dedupe = receipt.get("alert_dedupe_key")
        status = receipt.get("status")
        if receipt.get("format") \
                != ALERT_DELIVERY_RECEIPT_FORMAT:
            _audit_finding(findings, "chain_format_invalid",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="receipt format is not the "
                                  "delivery receipt format")
        if seq != index + 1:
            _audit_finding(findings, "chain_seq_gap", seq=seq,
                           envelope=env, channel=channel,
                           dedupe=dedupe,
                           detail=f"expected seq {index + 1}")
        if receipt.get("prev_receipt_sha256") != prev:
            _audit_finding(findings, "chain_prev_mismatch",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="prev_receipt_sha256 does not "
                                  "match the previous receipt")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        try:
            recomputed = _sha(body)
        except Exception:  # unhashable body is a finding
            recomputed = None
        if receipt.get("receipt_sha256") != recomputed:
            _audit_finding(findings, "chain_hash_mismatch",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="receipt hash does not "
                                  "recompute; tampered or "
                                  "forged receipt")
        if _is_hash(receipt.get("receipt_sha256")):
            prev = receipt["receipt_sha256"]
        if status not in ALERT_DELIVERY_STATUSES:
            _audit_finding(findings, "unknown_delivery_status",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="status outside the closed "
                                  "delivery vocabulary")
        label = receipt.get("evidence_label")
        live = receipt.get("live")
        if label == "fixture" and (
                live is True or status == "delivered_live"):
            _audit_finding(findings, "fixture_as_live",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="fixture delivery claimed "
                                  "live; fixture is never live")
        elif status == "delivered_live" and label != "live":
            _audit_finding(
                findings, "evidence_label_inconsistent",
                seq=seq, envelope=env, channel=channel,
                dedupe=dedupe,
                detail="delivered_live without a live "
                       "evidence label")
        elif status == "delivered_fixture" \
                and label != "fixture":
            _audit_finding(
                findings, "evidence_label_inconsistent",
                seq=seq, envelope=env, channel=channel,
                dedupe=dedupe,
                detail="delivered_fixture without a fixture "
                       "evidence label")
        if live is not (status == "delivered_live"):
            _audit_finding(findings, "live_flag_inconsistent",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="live flag disagrees with "
                                  "the delivery status")
        if status in _DELIVERY_DELIVERED_STATUSES \
                and not receipt.get("provider_ref"):
            _audit_finding(findings, "provider_ref_missing",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="delivered receipt carries "
                                  "no provider reference")
        if receipt.get("digest_receipt_sha256") \
                != digest["digest_receipt_sha256"]:
            _audit_finding(findings, "digest_receipt_mismatch",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="receipt binds a different "
                                  "digest than the audited one")
        channel_row = parsed["channels"].get(channel) \
            if isinstance(channel, str) else None
        if channel_row is None:
            _audit_finding(findings, "channel_not_allowlisted",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="channel is not on the "
                                  "allowlist policy")
        else:
            if receipt.get("channel_kind") \
                    != channel_row["kind"]:
                _audit_finding(
                    findings, "channel_kind_mismatch",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="channel kind disagrees with the "
                           "allowlist policy")
            if receipt.get("target_ref_sha256") \
                    != channel_row["target_ref_sha256"]:
                _audit_finding(
                    findings, "target_ref_hash_mismatch",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="target hash disagrees with the "
                           "allowlisted target")
            if status in _DELIVERY_DELIVERED_STATUSES \
                    and not channel_row["enabled"]:
                _audit_finding(
                    findings, "disabled_channel_delivered",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="delivery to a disabled channel")
            alert = alerts.get(dedupe) \
                if isinstance(dedupe, str) else None
            if alert is not None and status in \
                    _DELIVERY_DELIVERED_STATUSES and \
                    alert["severity"] not in \
                    channel_row["severities"]:
                _audit_finding(
                    findings,
                    "severity_not_accepted_by_channel",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="channel does not accept this "
                           "alert severity")
        if env not in expected and status in \
                _DELIVERY_ATTEMPT_STATUSES:
            _audit_finding(findings, "envelope_not_in_plan",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="attempted envelope is not "
                                  "re-derived from digest + "
                                  "policy + age")
        decision = decisions.get(dedupe) \
            if isinstance(dedupe, str) else None
        if decision is not None:
            if receipt.get("escalation_level") \
                    != decision["escalation_level"] and \
                    status in _DELIVERY_ATTEMPT_STATUSES:
                _audit_finding(
                    findings, "escalation_tier_mismatch",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="receipt escalation level "
                           f"{receipt.get('escalation_level')!r} "
                           "!= age-derived level "
                           f"{decision['escalation_level']}")
            if decision.get("age_unknown") and isinstance(
                    receipt.get("escalation_level"), int) \
                    and receipt["escalation_level"] > 0:
                _audit_finding(
                    findings, "age_unknown_escalated",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="escalated with unknown alert age")
            if decision["decision"] == \
                    "below_min_severity" and status in \
                    _DELIVERY_DELIVERED_STATUSES:
                _audit_finding(
                    findings, "below_min_severity_delivered",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="delivered below the policy "
                           "minimum severity")
        alert = alerts.get(dedupe) \
            if isinstance(dedupe, str) else None
        if alert is not None and status in \
                _DELIVERY_DELIVERED_STATUSES:
            if alert["status"] == "acknowledged":
                _audit_finding(
                    findings, "delivered_while_acknowledged",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="delivered while acknowledged; "
                           "ack pauses delivery and is not "
                           "a fix")
            if alert["status"] == "suppressed":
                _audit_finding(
                    findings, "suppressed_delivered",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="delivered during a receipted "
                           "quiet period")
            if alert.get("acknowledgement", {}).get(
                    "status") == "fixed" or alert.get(
                    "status") == "fixed":
                _audit_finding(
                    findings, "ack_counted_as_fixed",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="acknowledgement counted as a fix")
        attempted = None
        try:
            attempted = _parse_time(
                receipt.get("attempted_at"))
        except Exception:
            _audit_finding(findings, "receipt_time_invalid",
                           seq=seq, envelope=env,
                           channel=channel, dedupe=dedupe,
                           detail="attempted_at is not a "
                                  "valid timestamp")
        if attempted is not None:
            if (attempted - moment).total_seconds() \
                    > MAX_CLOCK_SKEW_S:
                _audit_finding(
                    findings, "receipt_time_future", seq=seq,
                    envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="attempted_at is in the future")
            if prev_time is not None \
                    and attempted < prev_time:
                _audit_finding(
                    findings, "receipt_time_regression",
                    seq=seq, envelope=env, channel=channel,
                    dedupe=dedupe,
                    detail="attempted_at goes backwards in "
                           "the chain")
            prev_time = attempted
            if status in _DELIVERY_DELIVERED_STATUSES:
                for ack in acks:
                    if ack["alert_dedupe_key"] == dedupe \
                            and _parse_time(
                                ack["acknowledged_at"]) \
                            <= attempted < _parse_time(
                                ack["expires_at"]):
                        _audit_finding(
                            findings,
                            "delivered_while_acknowledged",
                            seq=seq, envelope=env,
                            channel=channel, dedupe=dedupe,
                            detail="delivered inside an "
                                   "acknowledgement window; "
                                   "ack is not a fix")
                        break
                for window in windows:
                    if window["alert_dedupe_key"] in (
                            None, dedupe) and window[
                            "rule"] in ("*", alert["rule"]
                                        if alert else None) \
                            and _parse_time(
                                window["starts_at"]) \
                            <= attempted < _parse_time(
                                window["ends_at"]):
                        _audit_finding(
                            findings, "suppressed_delivered",
                            seq=seq, envelope=env,
                            channel=channel, dedupe=dedupe,
                            detail="delivered inside a "
                                   "suppression window")
                        break
        if _is_hash(env):
            by_envelope.setdefault(env, []).append(receipt)
    # Per-envelope completeness, dedupe and cooldown.
    for envelope_sha, envelope in expected.items():
        rows = by_envelope.get(envelope_sha, [])
        delivered_rows = [r for r in rows if r.get("status")
                          in _DELIVERY_DELIVERED_STATUSES]
        if len(delivered_rows) > 1:
            _audit_finding(
                findings, "duplicate_delivery",
                envelope=envelope_sha,
                channel=envelope["channel_id"],
                dedupe=envelope["alert_dedupe_key"],
                detail=f"{len(delivered_rows)} delivered "
                       "receipts for one envelope; a "
                       "delivered envelope is never re-sent")
        attempts = []
        for row in rows:
            if row.get("status") in \
                    _DELIVERY_ATTEMPT_STATUSES:
                try:
                    attempts.append(_parse_time(
                        row.get("attempted_at")))
                except Exception:
                    pass
        attempts.sort()
        for earlier, later in zip(attempts, attempts[1:]):
            gap = (later - earlier).total_seconds()
            if 0 <= gap < cooldown_s:
                _audit_finding(
                    findings, "cooldown_violation",
                    envelope=envelope_sha,
                    channel=envelope["channel_id"],
                    dedupe=envelope["alert_dedupe_key"],
                    detail=f"sender attempts {int(gap)}s "
                           f"apart inside the {cooldown_s}s "
                           "cooldown")
                break
        if not rows:
            _audit_finding(
                findings, "missing_receipt_for_envelope",
                envelope=envelope_sha,
                channel=envelope["channel_id"],
                dedupe=envelope["alert_dedupe_key"],
                detail="expected envelope has no delivery "
                       "receipt at all")
            if envelope["escalation_level"] > 0:
                _audit_finding(
                    findings, "escalation_channel_missing",
                    envelope=envelope_sha,
                    channel=envelope["channel_id"],
                    dedupe=envelope["alert_dedupe_key"],
                    detail="escalation envelope was never "
                           "attempted")
        elif not delivered_rows:
            failed = [r for r in rows if r.get("status") in (
                "failed", "rung_down_sender_exception",
                "rung_down_sender_result_invalid",
                "rung_down_no_sender_injected")]
            dead = [r for r in rows
                    if r.get("status") == "dead_letter"]
            if len(failed) >= dead_letter_after and not dead:
                _audit_finding(
                    findings, "dead_letter_missing",
                    envelope=envelope_sha,
                    channel=envelope["channel_id"],
                    dedupe=envelope["alert_dedupe_key"],
                    detail=f"{len(failed)} failed/rung-down "
                           "attempts and no dead-letter "
                           "receipt; failure is not parked "
                           "anywhere named")
            elif not dead:
                _audit_finding(
                    findings, "incomplete_delivery",
                    envelope=envelope_sha,
                    channel=envelope["channel_id"],
                    dedupe=envelope["alert_dedupe_key"],
                    detail="envelope attempted but never "
                           "delivered and not dead-lettered")
    # Partial delivery per alert: some channels delivered,
    # others not, is named rather than rounded up.
    per_alert: dict[str, list[bool]] = {}
    for envelope_sha, envelope in expected.items():
        rows = by_envelope.get(envelope_sha, [])
        per_alert.setdefault(
            envelope["alert_dedupe_key"], []).append(
            any(r.get("status")
                in _DELIVERY_DELIVERED_STATUSES
                for r in rows))
    for dedupe, states in per_alert.items():
        if any(states) and not all(states):
            _audit_finding(
                findings, "partial_delivery", dedupe=dedupe,
                detail=f"{sum(states)}/{len(states)} "
                       "envelopes delivered for this alert; "
                       "partial is not delivered")
    findings.sort(key=lambda f: (
        ALERT_SEVERITIES.index(f["severity"]), f["code"],
        f["seq"] or 0, f["envelope_sha256"] or ""))
    by_severity = {sev: 0 for sev in ALERT_SEVERITIES}
    by_code: dict[str, int] = {}
    for finding in findings:
        by_severity[finding["severity"]] += 1
        by_code[finding["code"]] = \
            by_code.get(finding["code"], 0) + 1
    verdict = "clean" if not findings else "findings"
    policy_sha = _sha({
        "channels": plan["channels"],
        "escalation_tiers": plan["escalation_tiers"],
        "min_severity": plan["min_severity"]})
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_audit",
        "format": ALERT_DELIVERY_AUDIT_FORMAT,
        "checked_at": moment.isoformat(),
        "verdict": verdict,
        "digest_receipt_sha256":
            digest["digest_receipt_sha256"],
        "policy_sha256": policy_sha,
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "receipts_audited": len(receipts),
        "chain_head_sha256": prev,
        "expected_envelopes": len(expected),
        "escalated_alerts": plan["escalated_alerts"],
        "cooldown_s": cooldown_s,
        "dead_letter_after": dead_letter_after,
        "findings": findings,
        "findings_total": len(findings),
        "findings_by_severity": by_severity,
        "findings_by_code": by_code,
        "finding_vocabulary":
            dict(ALERT_DELIVERY_AUDIT_FINDINGS),
        "delivery": "audit_only_no_external_send",
        "authority": "none: unkeyed hash receipt over the "
                     "findings, not a signature and not "
                     "live-delivery proof",
        "plain_summary": (
            f"delivery audit {verdict}: {len(receipts)} "
            f"receipt(s) against {len(expected)} expected "
            f"envelope(s), {len(findings)} finding(s) "
            f"({by_severity['critical']} critical, "
            f"{by_severity['high']} high); ack is never a "
            "fix, fixture is never live, and the audit "
            "sent nothing."),
        "honesty": "the audit recomputes hashes and "
                   "re-derives envelopes from the supplied "
                   "digest/policy/ages; a clean audit over "
                   "supplied evidence is not proof a sender "
                   "really delivered, and no authority is "
                   "minted",
    }
    report["audit_receipt_sha256"] = _sha(
        _audit_receipt_body(report))
    if audit_format != "json":
        rendered = render_alert_delivery_audit(
            report, audit_format)
        report["rendered"] = {
            "format": audit_format, "content": rendered,
            "bytes": len(rendered.encode()),
            "sha256": hashlib.sha256(
                rendered.encode()).hexdigest()}
    else:
        report["rendered"] = None
    return report


def _audit_receipt_body(report: dict[str, Any]) -> dict:
    return {
        "format": report.get("format"),
        "checked_at": report.get("checked_at"),
        "verdict": report.get("verdict"),
        "digest_receipt_sha256":
            report.get("digest_receipt_sha256"),
        "policy_sha256": report.get("policy_sha256"),
        "plan_receipt_sha256":
            report.get("plan_receipt_sha256"),
        "receipts_audited": report.get("receipts_audited"),
        "chain_head_sha256": report.get("chain_head_sha256"),
        "expected_envelopes": report.get("expected_envelopes"),
        "cooldown_s": report.get("cooldown_s"),
        "dead_letter_after": report.get("dead_letter_after"),
        "findings": report.get("findings"),
        "findings_by_severity":
            report.get("findings_by_severity"),
        "findings_by_code": report.get("findings_by_code"),
    }


def verify_alert_delivery_audit(report: Any) -> dict[str, Any]:
    """Recompute an audit receipt; forged authority refused.

    The receipt is an unkeyed hash: recomputation proves the
    report is internally consistent, never that it was signed
    or that delivery really happened.  Any claim of signed /
    authenticated / live authority, a verdict or count that
    disagrees with the findings, a finding outside the closed
    vocabulary, or a hash mismatch is refused by name.
    """
    _refuse_secret_shaped(report, "delivery audit report")
    if not isinstance(report, dict) \
            or report.get("format") \
            != ALERT_DELIVERY_AUDIT_FORMAT:
        raise ValueError(
            f"audit verify needs a "
            f"{ALERT_DELIVERY_AUDIT_FORMAT} report")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven", "authority_granted"):
        if report.get(claim):
            raise ValueError(
                f"forged authority: audit reports carry no "
                f"{claim!r} claim; the receipt is an unkeyed "
                "hash, not a signature")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        raise ValueError(
            "forged authority: audit authority must read "
            "'none: ...'; no authority is minted")
    findings = report.get("findings")
    if not isinstance(findings, list):
        raise ValueError("audit findings must be a list")
    by_severity = {sev: 0 for sev in ALERT_SEVERITIES}
    by_code: dict[str, int] = {}
    for finding in findings:
        if not isinstance(finding, dict) \
                or finding.get("code") not in \
                ALERT_DELIVERY_AUDIT_FINDINGS:
            raise ValueError(
                "finding code outside the closed audit "
                "vocabulary; refused")
        if finding.get("severity") != \
                ALERT_DELIVERY_AUDIT_FINDINGS[
                    finding["code"]]:
            raise ValueError(
                "finding severity disagrees with the closed "
                "vocabulary; refused")
        by_severity[finding["severity"]] += 1
        by_code[finding["code"]] = \
            by_code.get(finding["code"], 0) + 1
    if report.get("findings_total") != len(findings) \
            or report.get("findings_by_severity") \
            != by_severity \
            or report.get("findings_by_code") != by_code:
        raise ValueError(
            "audit counts disagree with the findings; "
            "refused")
    verdict = "clean" if not findings else "findings"
    if report.get("verdict") != verdict:
        raise ValueError(
            "audit verdict disagrees with the findings; a "
            "clean verdict over findings is forged")
    if report.get("audit_receipt_sha256") != _sha(
            _audit_receipt_body(report)):
        raise ValueError(
            "audit receipt hash mismatch; a tampered audit "
            "report is refused")
    return {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_audit_verify",
        "format": ALERT_DELIVERY_AUDIT_FORMAT,
        "valid": True, "verdict": verdict,
        "findings_total": len(findings),
        "findings_by_severity": by_severity,
        "audit_receipt_sha256":
            report["audit_receipt_sha256"],
        "chain_head_sha256": report.get("chain_head_sha256"),
        "authority": "none: recomputation proves internal "
                     "consistency only, not signature or "
                     "live delivery",
        "plain_summary": (
            f"delivery audit receipt recomputes: verdict "
            f"{verdict}, {len(findings)} finding(s); no "
            "authority is minted by recomputation."),
    }


def render_alert_delivery_audit(report: dict[str, Any],
                                audit_format: str) -> str:
    """Deterministic escaped audit digest; sends nothing."""
    if audit_format not in ("markdown", "html", "ascii"):
        raise ValueError(
            "audit render format must be markdown, html, or "
            f"ascii, got {audit_format!r}")
    rows = report["findings"][:100]
    truncated = max(0, len(report["findings"]) - len(rows))
    if audit_format == "markdown":
        lines = [
            "# Proof alert delivery audit (not sent)", "",
            f"- {_md_escape(report['plain_summary'])}",
            f"- Verdict: {report['verdict']}",
            f"- Receipt: `{report['audit_receipt_sha256']}`",
            f"- Chain head: `{report['chain_head_sha256']}`",
            "", "| Severity | Finding | Channel | Detail |",
            "| --- | --- | --- | --- |"]
        lines += [
            f"| {f['severity']} | {_md_escape(f['code'])} | "
            f"{_md_escape(f['channel_id'] or '-')} | "
            f"{_md_escape(f['detail'])} |" for f in rows]
        if truncated:
            lines.append(
                f"\n_{truncated} more findings not rendered; "
                "the receipt binds the full set._")
        lines += ["", f"_{_md_escape(report['honesty'])}_"]
        rendered = "\n".join(lines) + "\n"
    elif audit_format == "html":
        esc = html.escape
        body = "".join(
            f"<tr><td>{esc(f['severity'])}</td>"
            f"<td>{esc(f['code'])}</td>"
            f"<td>{esc(f['channel_id'] or '-')}</td>"
            f"<td>{esc(f['detail'])}</td></tr>" for f in rows)
        note = (f"<p>{truncated} more findings not rendered; "
                "the receipt binds the full set.</p>"
                if truncated else "")
        rendered = (
            "<section class=\"proof-alert-delivery-audit\">"
            "<h1>Proof alert delivery audit (not sent)</h1>"
            f"<p>{esc(report['plain_summary'])}</p>"
            f"<p>Verdict: {esc(report['verdict'])}</p>"
            f"<p>Receipt: <code>"
            f"{esc(report['audit_receipt_sha256'])}</code></p>"
            "<table><thead><tr><th>Severity</th>"
            "<th>Finding</th><th>Channel</th><th>Detail</th>"
            f"</tr></thead><tbody>{body}</tbody></table>"
            f"{note}<p>{esc(report['honesty'])}</p>"
            "</section>\n")
    else:
        lines = [
            "Proof alert delivery audit (not sent)",
            _ascii_text(report["plain_summary"]),
            f"Verdict: {report['verdict']}",
            f"Receipt: {report['audit_receipt_sha256']}",
            f"Chain head: {report['chain_head_sha256']}", ""]
        lines += [
            f"  [{f['severity']}] {f['code']} "
            f"({f['channel_id'] or '-'}): "
            f"{_ascii_text(f['detail'])}" for f in rows]
        if truncated:
            lines.append(
                f"  ... {truncated} more findings not "
                "rendered; the receipt binds the full set")
        lines += ["", _ascii_text(report["honesty"])]
        rendered = "\n".join(lines) + "\n"
    if len(rendered.encode()) > MAX_DASHBOARD_RENDER_BYTES:
        raise ValueError(
            f"audit rendering {len(rendered.encode())} bytes "
            f"exceeds cap {MAX_DASHBOARD_RENDER_BYTES}; "
            "refused, never truncated mid-table")
    return rendered


# ------------------------------------------------------------------
# Proof alert delivery audit watch: one audit poll compared
# against caller-owned previous state.  The previous receipt is
# hash-verified strict (tampered state refused named, never
# compared unverified), thresholds are sealed into a hashed
# spec, and the result is receipt-only: no scheduler, no
# persistence, no external send.  Ack is never a fix, fixture
# is never live, and the unkeyed hash proves internal
# consistency only, never authenticity or live delivery.
# ------------------------------------------------------------------

ALERT_DELIVERY_AUDIT_WATCH_FORMAT = (
    "verification-fabric-proof-alert-delivery-audit-watch/1")
ALERT_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding", "finding_resolved",
    "dead_letter_growth", "ack_rate_drop", "fixture_as_live",
    "recovered", "rung_down")
MAX_AUDIT_WATCH_LABEL = 80
MAX_AUDIT_WATCH_DEAD_GROWTH = 1000
MAX_AUDIT_WATCH_FINDINGS = 100_000


def _audit_watch_rate(name: str, value: Any,
                      default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not 0 <= float(value) <= 1:
        raise ValueError(
            f"{name} must be a number 0..1, got {value!r}; "
            "booleans are not numbers, refused never clamped")
    return float(value)


def _audit_watch_spec(label: Any, ack_floor: Any,
                      ack_drop: Any, dead_growth: Any,
                      severities: Any) -> dict[str, Any]:
    if label is None:
        label = ""
    if not isinstance(label, str) \
            or len(label.strip()) > MAX_AUDIT_WATCH_LABEL:
        raise ValueError(
            "audit_watch_label must be a string of "
            f"<= {MAX_AUDIT_WATCH_LABEL} chars")
    _refuse_secret_shaped(label, "audit_watch_label")
    if dead_growth is None:
        dead_growth = 1
    dead_growth = _bounded_int(
        dead_growth, "audit_watch_dead_letter_growth", 1,
        MAX_AUDIT_WATCH_DEAD_GROWTH)
    if severities is None or severities == "":
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [p.strip() for p in severities.split(",")
                  if p.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            s not in ALERT_SEVERITIES for s in chosen):
        raise ValueError(
            "audit_watch_finding_severities must be a "
            "duplicate-free subset of "
            f"{list(ALERT_SEVERITIES)}")
    spec = {
        "label": label.strip(),
        "ack_rate_floor": _audit_watch_rate(
            "audit_watch_ack_rate_floor", ack_floor, 0.0),
        "ack_rate_drop": _audit_watch_rate(
            "audit_watch_ack_rate_drop", ack_drop, 0.2),
        "dead_letter_growth": dead_growth,
        "finding_severities": [
            s for s in ALERT_SEVERITIES if s in chosen],
    }
    spec["spec_sha256"] = _sha(spec)
    return spec


def _audit_watch_snapshot(report: dict, receipts: Any,
                          acknowledgements: Any
                          ) -> dict[str, Any]:
    by_code = dict(report.get("findings_by_code") or {})
    dead = None
    if isinstance(receipts, list):
        dead = sum(1 for r in receipts
                   if isinstance(r, dict)
                   and r.get("status") == "dead_letter")
    acked = None
    ack_rate = None
    expected = report.get("expected_envelopes")
    if isinstance(acknowledgements, list) \
            and isinstance(expected, int) and expected > 0:
        keys = {a.get("alert_dedupe_key") or a.get("dedupe_key")
                for a in acknowledgements
                if isinstance(a, dict)}
        keys.discard(None)
        acked = min(len(keys), expected)
        ack_rate = round(acked / expected, 6)
    return {
        "audit_receipt_sha256":
            report.get("audit_receipt_sha256"),
        "chain_head_sha256": report.get("chain_head_sha256"),
        "verdict": report.get("verdict"),
        "findings_total": report.get("findings_total"),
        "findings_by_severity":
            dict(report.get("findings_by_severity") or {}),
        "findings_by_code": by_code,
        "receipts_audited": report.get("receipts_audited"),
        "expected_envelopes": expected,
        "dead_letter_count": dead,
        "acked_alerts": acked,
        "ack_rate": ack_rate,
        "fixture_as_live": by_code.get("fixture_as_live", 0) > 0,
    }


def _validate_audit_watch_snapshot(snap: Any) -> dict | None:
    if not isinstance(snap, dict):
        return None
    by_code = snap.get("findings_by_code")
    by_sev = snap.get("findings_by_severity")
    if not isinstance(by_code, dict) \
            or not isinstance(by_sev, dict):
        return None
    counts = {sev: 0 for sev in ALERT_SEVERITIES}
    for code, n in by_code.items():
        if code not in ALERT_DELIVERY_AUDIT_FINDINGS \
                or isinstance(n, bool) \
                or not isinstance(n, int) \
                or not 0 < n <= MAX_AUDIT_WATCH_FINDINGS:
            return None
        counts[ALERT_DELIVERY_AUDIT_FINDINGS[code]] += n
    if by_sev != counts \
            or snap.get("findings_total") != sum(counts.values()):
        return None
    verdict = "clean" if not by_code else "findings"
    if snap.get("verdict") != verdict:
        return None
    for field in ("receipts_audited", "expected_envelopes"):
        v = snap.get(field)
        if isinstance(v, bool) or not isinstance(v, int) \
                or not 0 <= v <= MAX_AUDIT_WATCH_FINDINGS:
            return None
    dead = snap.get("dead_letter_count")
    if dead is not None and (isinstance(dead, bool)
                             or not isinstance(dead, int)
                             or not 0 <= dead
                             <= MAX_AUDIT_WATCH_FINDINGS):
        return None
    rate = snap.get("ack_rate")
    if rate is not None and (isinstance(rate, bool)
                             or not isinstance(rate, (int, float))
                             or not 0 <= float(rate) <= 1):
        return None
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return None
    if not _is_hash(snap.get("audit_receipt_sha256")):
        return None
    return snap


def _parse_previous_audit_watch(previous: Any) -> dict:
    """Hash-verified previous state or a named refusal.

    Accepts a prior watch result/receipt or a bare prior audit
    report as the baseline snapshot.  Returns {snapshot,
    previous_hash, spec_sha256, rung_down}."""
    _refuse_secret_shaped(previous, "previous_audit_watch")
    if isinstance(previous, str):
        try:
            previous = json.loads(previous)
        except ValueError:
            raise ValueError(
                "previous_audit_watch must be an object or "
                "its JSON") from None
    if not isinstance(previous, dict):
        raise ValueError(
            "previous_audit_watch must be an object or its JSON")
    receipt = previous.get("watch_receipt")
    if isinstance(receipt, dict):
        previous = receipt
    if previous.get("format") == \
            ALERT_DELIVERY_AUDIT_WATCH_FORMAT:
        body = {k: v for k, v in previous.items()
                if k != "watch_receipt_sha256"}
        if previous.get("watch_receipt_sha256") != _sha(body):
            raise ValueError(
                "previous_audit_watch receipt hash mismatch; "
                "tampered state refused, never compared "
                "unverified")
        snap = _validate_audit_watch_snapshot(
            previous.get("snapshot"))
        if snap is None and not previous.get("rung_down"):
            raise ValueError(
                "previous_audit_watch snapshot inconsistent "
                "with the closed finding vocabulary; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["watch_receipt_sha256"],
                "spec_sha256": (previous.get("spec") or {}).get(
                    "spec_sha256"),
                "rung_down": bool(previous.get("rung_down"))}
    if previous.get("format") == ALERT_DELIVERY_AUDIT_FORMAT:
        verify_alert_delivery_audit(previous)
        snap = _audit_watch_snapshot(previous, None, None)
        if _validate_audit_watch_snapshot(snap) is None:
            raise ValueError(
                "previous_audit_watch audit snapshot "
                "inconsistent; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["audit_receipt_sha256"],
                "spec_sha256": None, "rung_down": False}
    raise ValueError(
        "previous_audit_watch carries no "
        f"{ALERT_DELIVERY_AUDIT_WATCH_FORMAT} or "
        f"{ALERT_DELIVERY_AUDIT_FORMAT} receipt; refused")


def _audit_watch_events(spec: dict, prev: dict | None,
                        snap: dict | None,
                        rung_reason: str | None
                        ) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in ALERT_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({"event": name, **detail})

    if rung_reason is not None or snap is None:
        emit("rung_down", reason=rung_reason or "no_current_audit",
             comparison_claimed=False,
             carried_snapshot=prev is not None
             and prev.get("snapshot") is not None)
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"]["fixture_as_live"],
             note="fixture delivery claimed live; fixture is "
                  "never live delivery")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["verdict"] == "clean" \
                and not snap["fixture_as_live"]:
            emit("recovered",
                 note="previous poll rung-down, audit clean "
                      "again; no baseline was carried")
        else:
            emit("baseline",
                 verdict=snap["verdict"],
                 findings_total=snap["findings_total"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return events
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now_n = snap["findings_by_code"].get(code, 0)
        if now_n > was:
            row = {"code": code,
                   "severity":
                       ALERT_DELIVERY_AUDIT_FINDINGS[code],
                   "was": was, "now": now_n}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now_n < was:
            resolved_codes.append(
                {"code": code, "was": was, "now": now_n})
    if new_codes:
        emit("new_finding", findings=new_codes,
             below_severity=below)
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes,
             note="finding count fell; ack alone never "
                  "resolves a finding")
    dead_was, dead_now = (before.get("dead_letter_count"),
                          snap.get("dead_letter_count"))
    if dead_was is not None and dead_now is not None \
            and dead_now - dead_was >= spec["dead_letter_growth"]:
        emit("dead_letter_growth", was=dead_was, now=dead_now,
             growth=dead_now - dead_was,
             threshold=spec["dead_letter_growth"])
    rate_was, rate_now = before.get("ack_rate"), snap.get("ack_rate")
    triggers = []
    if rate_was is not None and rate_now is not None \
            and rate_was - rate_now >= spec["ack_rate_drop"] \
            and rate_was > rate_now:
        triggers.append("drop")
    if rate_now is not None and spec["ack_rate_floor"] > 0 \
            and rate_now < spec["ack_rate_floor"]:
        triggers.append("floor")
    if triggers:
        emit("ack_rate_drop", was=rate_was, now=rate_now,
             triggers=triggers,
             floor=spec["ack_rate_floor"],
             drop_threshold=spec["ack_rate_drop"],
             note="ack rate fell; ack is acknowledgement, "
                  "never a fix")
    if prev.get("rung_down") and snap["verdict"] == "clean" \
            and not snap["fixture_as_live"]:
        emit("recovered",
             note="previous poll rung-down, audit verdict "
                  "clean and fixture claim cleared")
    if not events:
        emit("no_change", verdict=snap["verdict"],
             findings_total=snap["findings_total"],
             below_severity_new=below,
             dead_letter_unknown=dead_now is None
             or dead_was is None,
             ack_rate_unknown=rate_now is None
             or rate_was is None,
             note="no gated change at or above the sealed "
                  "thresholds; below-threshold deltas named")
    return events


def watch_alert_delivery_audit(
        delivery_audit: Any = None, *,
        previous_audit_watch: Any = None,
        delivery_digest: Any = None, delivery_policy: Any = None,
        delivery_receipts: Any = None,
        acknowledgements: Any = None, suppressions: Any = None,
        alert_first_seen: Any = None, now: str | None = None,
        audit_cooldown_s: int = 3600,
        audit_dead_letter_after: int = 3,
        audit_watch_label: Any = None,
        audit_watch_ack_rate_floor: Any = None,
        audit_watch_ack_rate_drop: Any = None,
        audit_watch_dead_letter_growth: Any = None,
        audit_watch_finding_severities: Any = None
        ) -> dict[str, Any]:
    """One audit poll vs caller-owned previous state.

    Current audit is the supplied hash-verified
    ``delivery_audit`` report, or re-derived by re-running
    the audit over digest+policy+receipts.  An underivable or
    hash-inconsistent current audit is a named ``rung_down``
    event (comparison not claimed, last comparable snapshot
    carried forward), never a silent pass.  Receipt-only:
    nothing is sent, scheduled or persisted."""
    spec = _audit_watch_spec(
        audit_watch_label, audit_watch_ack_rate_floor,
        audit_watch_ack_rate_drop,
        audit_watch_dead_letter_growth,
        audit_watch_finding_severities)
    for name, value in (
            ("delivery_audit", delivery_audit),
            ("delivery_receipts", delivery_receipts),
            ("acknowledgements", acknowledgements)):
        _refuse_secret_shaped(value, name)
    prev = None
    if previous_audit_watch is not None:
        prev = _parse_previous_audit_watch(previous_audit_watch)
    snap = None
    rung_reason = None
    report = None
    if delivery_audit is not None:
        try:
            verify_alert_delivery_audit(delivery_audit)
            report = delivery_audit
        except ValueError:
            rung_reason = "current_audit_hash_inconsistent"
    elif delivery_digest is not None \
            and delivery_policy is not None:
        try:
            report = audit_alert_delivery(
                delivery_digest, delivery_policy,
                delivery_receipts,
                acknowledgements=acknowledgements,
                suppressions=suppressions,
                alert_first_seen=alert_first_seen, now=now,
                cooldown_s=audit_cooldown_s,
                dead_letter_after=audit_dead_letter_after)
        except ValueError:
            rung_reason = "current_audit_underivable"
    else:
        rung_reason = "no_current_audit_supplied"
    if report is not None:
        snap = _audit_watch_snapshot(
            report, delivery_receipts, acknowledgements)
        if _validate_audit_watch_snapshot(snap) is None:
            snap = None
            rung_reason = "current_audit_snapshot_inconsistent"
    events = _audit_watch_events(spec, prev, snap, rung_reason)
    event_names = [e["event"] for e in events]
    carried = snap
    if carried is None and prev is not None:
        carried = prev.get("snapshot")
    spec_changed = bool(
        prev is not None and prev.get("spec_sha256")
        and prev["spec_sha256"] != spec["spec_sha256"])
    body = {
        "format": ALERT_DELIVERY_AUDIT_WATCH_FORMAT,
        "spec": spec,
        "previous_hash": prev["previous_hash"] if prev else None,
        "previous_snapshot":
            prev.get("snapshot") if prev else None,
        "previous_rung_down":
            bool(prev and prev.get("rung_down")),
        "snapshot": carried,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "spec_changed": spec_changed,
        "events": events,
        "event_names": event_names,
        "delivery": "receipt_only_no_external_send",
        "authority": "none: unkeyed hash receipt over the "
                     "comparison, not a signature and not "
                     "live-delivery proof",
    }
    receipt = {**body, "watch_receipt_sha256": _sha(body)}
    return {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_audit_watch",
        "format": ALERT_DELIVERY_AUDIT_WATCH_FORMAT,
        "events": events, "event_names": event_names,
        "event_vocabulary":
            list(ALERT_DELIVERY_AUDIT_WATCH_EVENTS),
        "snapshot": carried,
        "previous_hash": body["previous_hash"],
        "spec": spec, "spec_changed": spec_changed,
        "rung_down": rung_reason is not None,
        "watch_receipt": receipt,
        "watch_receipt_sha256": receipt["watch_receipt_sha256"],
        "delivery": "receipt_only_no_external_send",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "ack_is_fix": False, "fixture_is_live": False,
        "authority": body["authority"],
        "plain_summary": (
            "delivery audit watch: "
            + ", ".join(event_names)
            + "; receipt-only, nothing sent, ack is never a "
              "fix and fixture is never live."),
        "honesty": "comparison over caller-supplied audit "
                   "evidence; the unkeyed hash proves "
                   "internal consistency, not authenticity, "
                   "and no scheduler or persistence is "
                   "claimed -- the caller owns the receipt",
    }


def verify_alert_delivery_audit_watch(receipt: Any
                                      ) -> dict[str, Any]:
    """Re-derive a watch receipt: hash, spec seal, snapshot
    consistency and the event list recomputed from the bound
    previous/current snapshots.  Forged authority refused."""
    _refuse_secret_shaped(receipt, "audit watch receipt")
    if isinstance(receipt, dict) and isinstance(
            receipt.get("watch_receipt"), dict):
        receipt = receipt["watch_receipt"]
    if isinstance(receipt, str):
        try:
            receipt = json.loads(receipt)
        except ValueError:
            raise ValueError(
                "audit watch verify needs a watch receipt "
                "object or its JSON") from None
    if not isinstance(receipt, dict) or receipt.get("format") \
            != ALERT_DELIVERY_AUDIT_WATCH_FORMAT:
        raise ValueError(
            "audit watch verify needs a "
            f"{ALERT_DELIVERY_AUDIT_WATCH_FORMAT} receipt")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven", "authority_granted",
                  "external_send_claimed"):
        if receipt.get(claim):
            raise ValueError(
                f"forged authority: watch receipts carry no "
                f"{claim!r} claim; the receipt is an unkeyed "
                "hash, not a signature")
    authority = receipt.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        raise ValueError(
            "forged authority: watch authority must read "
            "'none: ...'; no authority is minted")
    if receipt.get("delivery") != "receipt_only_no_external_send":
        raise ValueError(
            "watch delivery must be receipt-only; an "
            "external-send claim is forged")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_sha256"}
    if spec.get("spec_sha256") != _sha(sealed):
        raise ValueError(
            "watch spec seal mismatch; thresholds were "
            "changed after sealing, refused")
    body = {k: v for k, v in receipt.items()
            if k != "watch_receipt_sha256"}
    if receipt.get("watch_receipt_sha256") != _sha(body):
        raise ValueError(
            "watch receipt hash mismatch; a tampered watch "
            "receipt is refused")
    snap = receipt.get("snapshot")
    if snap is not None \
            and _validate_audit_watch_snapshot(snap) is None:
        raise ValueError(
            "watch snapshot inconsistent with the closed "
            "finding vocabulary; refused")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None \
            and _validate_audit_watch_snapshot(prev_snap) is None:
        raise ValueError(
            "watch previous snapshot inconsistent; refused")
    prev = None
    if receipt.get("previous_hash") is not None:
        prev = {"snapshot": prev_snap,
                "previous_hash": receipt["previous_hash"],
                "spec_sha256": None,
                "rung_down": bool(
                    receipt.get("previous_rung_down"))}
    current = None if receipt.get("rung_down") else snap
    events = _audit_watch_events(
        spec, prev, current, receipt.get("rung_reason"))
    if events != receipt.get("events") or [
            e["event"] for e in events] != receipt.get(
                "event_names"):
        raise ValueError(
            "watch events do not re-derive from the bound "
            "snapshots and sealed spec; refused")
    return {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_audit_watch_verify",
        "format": ALERT_DELIVERY_AUDIT_WATCH_FORMAT,
        "valid": True,
        "event_names": receipt.get("event_names"),
        "watch_receipt_sha256":
            receipt["watch_receipt_sha256"],
        "authority": "none: recomputation proves internal "
                     "consistency only, not signature or "
                     "live delivery",
        "plain_summary": (
            "delivery audit watch receipt re-derives: "
            + ", ".join(receipt.get("event_names") or [])
            + "; no authority is minted by recomputation."),
    }


# ------------------------------------------------------------------
# Proof alert delivery audit watch delivery successor.
#
# The watch slice is receipt-only.  This slice turns a
# hash-verified watch receipt's events into delivery envelopes
# for allowlisted channels and, only through an operator-
# injected sender seam, attempts delivery -- exactly the
# alert-delivery discipline: strict-bool authorization, no
# sender on the tool/endpoint surface (named rung-down, no
# external send claimed), fixture delivery never live, ack
# never a fix, delivered envelopes never re-sent, every
# outcome a hash-chained receipt.  no_change is quiet: it
# plans no envelope, named as a decision, never spam.
# ------------------------------------------------------------------

ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (
    "verification-fabric-proof-alert-delivery-audit-watch-"
    "delivery/1")
ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT = (
    "verification-fabric-proof-alert-delivery-audit-watch-"
    "delivery-receipt/1")
# Event -> delivery severity.  new_finding takes the highest
# severity among its findings; no_change delivers nothing.
_AUDIT_WATCH_EVENT_SEVERITY = {
    "baseline": "low",
    "finding_resolved": "low",
    "recovered": "low",
    "ack_rate_drop": "medium",
    "dead_letter_growth": "high",
    "rung_down": "high",
    "fixture_as_live": "critical",
}


def _watch_receipt_of(value: Any) -> dict[str, Any]:
    """Hash-verified watch receipt or a named refusal."""
    _refuse_secret_shaped(value, "audit_watch_receipt")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(
                "audit_watch_receipt must be an object or "
                "its JSON") from None
    if isinstance(value, dict) and isinstance(
            value.get("watch_receipt"), dict):
        value = value["watch_receipt"]
    verify_alert_delivery_audit_watch(value)
    return value


def _watch_event_severity(event: dict[str, Any]) -> str:
    name = event.get("event")
    if name == "new_finding":
        severities = [row.get("severity") for row in
                      event.get("findings") or []
                      if isinstance(row, dict)]
        for severity in ALERT_SEVERITIES:
            if severity in severities:
                return severity
        return "high"
    return _AUDIT_WATCH_EVENT_SEVERITY[name]


def _verify_watch_delivery_chain(receipts: Any,
                                 ) -> list[dict]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) or len(receipts) > \
            MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "watch delivery receipts must be a list of at "
            f"most {MAX_ALERT_DELIVERY_RECEIPTS}; refused, "
            "never truncated into a shorter history")
    _refuse_secret_shaped(receipts, "watch delivery receipts")
    prev = "genesis"
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict) or receipt.get(
                "format") != \
                ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT \
                or receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or not _is_hash(receipt.get("envelope_sha256")) \
                or receipt.get("status") not in \
                ALERT_DELIVERY_STATUSES:
            raise ValueError(
                f"watch delivery chain broken at receipt "
                f"{index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"watch delivery receipt {index} hash "
                "mismatch; tampered delivery history is "
                "refused")
        if receipt.get("live") is not (
                receipt.get("status") == "delivered_live"):
            raise ValueError(
                "watch delivery live flag inconsistent; "
                "fixture is never live")
        if receipt.get("fixture") and receipt.get("live"):
            raise ValueError(
                "fixture-as-live in watch delivery chain; "
                "refused")
        proof = receipt.get("proof")
        if proof is not None and (
                not isinstance(proof, dict)
                or proof.get("encoded") is not True
                or (proof.get("acked") and not (
                    proof.get("handed_off")
                    and proof.get("received")))):
            raise ValueError(
                "watch delivery proof inconsistent in "
                "chain; encoded != handed_off != received "
                "!= acked, refused")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def verify_alert_delivery_audit_watch_delivery_chain(
        receipts: Any) -> dict[str, Any]:
    """Public chain check: valid, or the first broken receipt."""
    try:
        chain = _verify_watch_delivery_chain(receipts)
    except ValueError as exc:
        return {"valid": False, "broken": str(exc),
                "receipts": 0, "chain_head_sha256": None}
    return {"valid": True, "broken": None,
            "receipts": len(chain),
            "chain_head_sha256": (
                chain[-1]["receipt_sha256"] if chain
                else "genesis")}


# --- Watch-delivery hardening successor (stacked on #164). ---
# Closes the noted gaps in the first watch-delivery slice:
# caller-owned prior_delivery with dedupe + cooldown suppression,
# bounded retry scheduled from an injected clock (no sleep, no
# scheduler claim), masked-target per-kind renderers (the raw
# target rides only in the envelope handed to the injected
# sender), and distinct proof levels encoded != handed_off !=
# received != acked.  Fixture is never live, ack is never fixed,
# authorize is strict-bool exactly True, and verify re-derives
# the chain, envelope hashes, counts, partial flag and -- when
# watch receipt + policy ride along -- the envelopes themselves.

WATCH_DELIVERY_RENDERERS = {
    "team_chat": "plain_text", "email": "plain_text",
    "webhook_digest": "json", "incident_queue": "plain_short"}
WATCH_DELIVERY_PROOF_LEVELS = (
    "encoded", "handed_off", "received", "acked")
MAX_WATCH_DELIVERY_ATTEMPTS = 5
MAX_WATCH_DELIVERY_COOLDOWN_S = 86_400
MAX_WATCH_DELIVERY_BACKOFF_S = 3_600
_WATCH_ATTEMPT_STATUSES = frozenset({
    "delivered_live", "delivered_fixture", "handed_off",
    "received", "nacked", "failed", "dead_letter",
    "rung_down_sender_exception",
    "rung_down_sender_result_invalid"})


def _watch_delivery_policy(policy: Any) -> dict[str, Any]:
    """Allowlist policy plus watch-delivery bounds.

    The bounds ride the same policy object (cooldown_s,
    max_attempts, retry_backoff_s, fixture) and are validated
    here, strict and never clamped; the shared delivery policy
    parser still refuses every other unknown key, so a typo
    cannot widen delivery on any surface.
    """
    if not isinstance(policy, dict):
        raise ValueError(
            "delivery policy must be an object naming "
            "allowlisted channels")
    rest = dict(policy)
    numbers = {}
    for name, default, low, high in (
            ("cooldown_s", 0, 0,
             MAX_WATCH_DELIVERY_COOLDOWN_S),
            ("max_attempts", 1, 1,
             MAX_WATCH_DELIVERY_ATTEMPTS),
            ("retry_backoff_s", 60, 0,
             MAX_WATCH_DELIVERY_BACKOFF_S)):
        numbers[name] = _bounded_int(
            rest.pop(name, default),
            f"watch delivery policy {name}", low, high)
    fixture = rest.pop("fixture", False)
    _strict_bool(fixture, "watch delivery policy fixture")
    parsed = _delivery_policy(rest)
    parsed.update(numbers)
    parsed["fixture"] = fixture
    return parsed


def _watch_delivery_now(clock: Any,
                        now: Any) -> datetime:
    """Injected clock wins; epoch/ISO/datetime all parse.

    The organ never sleeps and claims no scheduler: the clock
    only stamps receipts and nominal retry times.
    """
    if clock is not None:
        if not callable(clock):
            raise ValueError(
                "delivery clock must be callable or None "
                "(injected seam only)")
        value = clock()
    elif now not in (None, ""):
        value = now
    else:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, bool):
        raise ValueError(
            "delivery clock must return epoch seconds, an "
            "ISO timestamp or a datetime, not a bool")
    elif isinstance(value, (int, float)):
        if not math.isfinite(float(value)) or value < 0:
            raise ValueError(
                "delivery clock epoch must be finite >= 0")
        moment = datetime.fromtimestamp(
            float(value), timezone.utc)
    elif isinstance(value, str):
        moment = _parse_time(value)
    else:
        raise ValueError(
            "delivery clock must return epoch seconds, an "
            "ISO timestamp or a datetime")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _mask_watch_target(kind: str, target: str) -> str:
    if "@" in target:
        local, _, domain = target.partition("@")
        return f"{local[:2]}***@{domain}"
    if "://" in target:
        host = target.split("://", 1)[-1].split("/", 1)[0]
        return f"https://{host}/***"
    return f"{target[:2]}***"


def _render_watch_delivery(kind: str, event: dict,
                           severity: str,
                           masked: str) -> Any:
    text = (f"Proof alert delivery audit watch "
            f"{event['event']} ({severity}) to {masked}; "
            "ack is not a fix, fixture is not live")
    if kind == "webhook_digest":
        return {"event": event["event"],
                "severity": severity, "text": text,
                "target_masked": masked,
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True}
    if kind == "email":
        return {"subject": "[proof audit watch] "
                           f"{event['event']} ({severity})",
                "body": text}
    if kind == "incident_queue":
        return text[:160]
    return text


def _prior_watch_receipts(prior_receipts: Any,
                          prior_delivery: Any) -> list[dict]:
    """Caller-owned prior delivery: receipts list or report."""
    extracted = None
    if prior_delivery not in (None, ""):
        _refuse_secret_shaped(prior_delivery,
                              "prior_delivery")
        value = prior_delivery
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError(
                    "prior_delivery must be a delivery "
                    "report, a receipts list or their "
                    "JSON") from None
        if isinstance(value, dict):
            extracted = value.get("receipts")
            if extracted is None and isinstance(
                    value.get("delivery_report"), dict):
                extracted = value["delivery_report"].get(
                    "receipts")
        else:
            extracted = value
        if extracted is None:
            raise ValueError(
                "prior_delivery report carries no receipts; "
                "dedupe/cooldown cannot be derived")
    if prior_receipts is not None and extracted is not None \
            and prior_receipts != extracted:
        raise ValueError(
            "prior_receipts and prior_delivery disagree; "
            "send one caller-owned history, not two")
    return _verify_watch_delivery_chain(
        extracted if extracted is not None
        else prior_receipts)


def _cooldown_key(event: Any, channel_id: Any,
                  target_hash: Any) -> str:
    return _sha({"event": event, "channel_id": channel_id,
                 "target_ref_sha256": target_hash})


def _plan_watch_delivery(audit_watch_receipt: Any,
                         policy: Any, *,
                         prior_receipts: Any = None,
                         prior_delivery: Any = None,
                         now: Any = None,
                         clock: Any = None,
                         include_target: bool = False
                         ) -> dict[str, Any]:
    receipt = _watch_receipt_of(audit_watch_receipt)
    _refuse_secret_shaped(policy, "delivery policy")
    parsed = _watch_delivery_policy(policy)
    chain = _prior_watch_receipts(prior_receipts,
                                  prior_delivery)
    moment = _watch_delivery_now(clock, now)
    delivered_hashes = {
        r["envelope_sha256"] for r in chain
        if r.get("status") in ("delivered_live",
                               "delivered_fixture")}
    delivered_keys = {
        (r.get("watch_receipt_sha256"), r.get("event"),
         r.get("channel_id"), r.get("target_ref_sha256"))
        for r in chain if r.get("status") in (
            "delivered_live", "delivered_fixture")}
    attempts: dict[str, int] = {}
    last_attempt: dict[str, datetime] = {}
    for row in chain:
        attempts[row["envelope_sha256"]] = attempts.get(
            row["envelope_sha256"], 0) + 1
        if row.get("status") in _WATCH_ATTEMPT_STATUSES:
            key = row.get("cooldown_key") or _cooldown_key(
                row.get("event"), row.get("channel_id"),
                row.get("target_ref_sha256"))
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            if key not in last_attempt or \
                    at > last_attempt[key]:
                last_attempt[key] = at
    min_index = ALERT_SEVERITIES.index(parsed["min_severity"])
    envelopes: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for index, event in enumerate(receipt["events"]):
        name = event["event"]
        if name == "no_change":
            decisions.append({
                "event_index": index, "event": name,
                "severity": "low",
                "decision": "quiet_no_change_no_delivery"})
            continue
        severity = _watch_event_severity(event)
        if ALERT_SEVERITIES.index(severity) > min_index:
            decisions.append({
                "event_index": index, "event": name,
                "severity": severity,
                "decision": "below_min_severity"})
            continue
        channel_ids = [c["channel_id"]
                       for c in parsed["channels"].values()
                       if c["enabled"]
                       and severity in c["severities"]]
        decisions.append({
            "event_index": index, "event": name,
            "severity": severity, "decision": "deliver",
            "channel_ids": channel_ids})
        for channel_id in channel_ids:
            channel = parsed["channels"][channel_id]
            masked = _mask_watch_target(
                channel["kind"], channel["target_ref"])
            rendered = _render_watch_delivery(
                channel["kind"], event, severity, masked)
            cooldown_key = _cooldown_key(
                name, channel_id,
                channel["target_ref_sha256"])
            envelope_body = {
                "format":
                    ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
                "watch_receipt_sha256":
                    receipt["watch_receipt_sha256"],
                "event_index": index,
                "event": name,
                "event_sha256": _sha(event),
                "severity": severity,
                "channel_id": channel_id,
                "channel_kind": channel["kind"],
                "renderer": WATCH_DELIVERY_RENDERERS[
                    channel["kind"]],
                "target_masked": masked,
                "target_ref_sha256":
                    channel["target_ref_sha256"],
                "rendered_sha256": _sha(rendered),
                "dedupe_key": _sha({
                    "watch": receipt["watch_receipt_sha256"],
                    "event": name,
                    "channel_id": channel_id,
                    "target": channel["target_ref_sha256"]}),
                "cooldown_key": cooldown_key,
                "fixture": parsed["fixture"],
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True,
            }
            envelope_sha = _sha(envelope_body)
            duplicate = envelope_sha in delivered_hashes \
                or (receipt["watch_receipt_sha256"], name,
                    channel_id,
                    channel["target_ref_sha256"]) \
                in delivered_keys
            cooled_until = None
            if parsed["cooldown_s"] > 0 and not duplicate:
                last = last_attempt.get(cooldown_key)
                if last is not None and (
                        moment - last).total_seconds() \
                        < parsed["cooldown_s"]:
                    cooled_until = (
                        last + timedelta(
                            seconds=parsed["cooldown_s"])
                    ).isoformat()
            envelope = {
                **envelope_body,
                "envelope_sha256": envelope_sha,
                "rendered": rendered,
                "duplicate_of_delivered": duplicate,
                "suppressed_cooldown":
                    cooled_until is not None,
                "cooldown_until": cooled_until,
                "prior_attempts":
                    attempts.get(envelope_sha, 0),
            }
            if include_target:
                # Raw target rides only in the envelope
                # handed to the injected sender; plans,
                # receipts and renderers carry the mask.
                envelope["target_ref"] = channel["target_ref"]
            envelopes.append(envelope)
    if len(envelopes) > MAX_ALERT_ENVELOPES:
        raise ValueError(
            f"{len(envelopes)} envelopes exceeds cap "
            f"{MAX_ALERT_ENVELOPES}; refused, never "
            "truncated into a quieter delivery")
    plan: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_audit_watch_delivery_plan",
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "watch_receipt_sha256":
            receipt["watch_receipt_sha256"],
        "event_names": list(receipt["event_names"]),
        "delivery": "planned_only_no_external_send",
        "channels": [{
            "channel_id": c["channel_id"],
            "kind": c["kind"],
            "renderer": WATCH_DELIVERY_RENDERERS[c["kind"]],
            "target_masked": _mask_watch_target(
                c["kind"], c["target_ref"]),
            "target_ref_sha256": c["target_ref_sha256"],
            "severities": c["severities"],
            "enabled": c["enabled"]}
            for c in parsed["channels"].values()],
        "min_severity": parsed["min_severity"],
        "policy": {
            "cooldown_s": parsed["cooldown_s"],
            "max_attempts": parsed["max_attempts"],
            "retry_backoff_s": parsed["retry_backoff_s"],
            "fixture": parsed["fixture"]},
        "decisions": decisions,
        "envelopes": envelopes,
        "envelopes_total": len(envelopes),
        "duplicates": sum(
            1 for e in envelopes
            if e["duplicate_of_delivered"]),
        "suppressed_cooldown": sum(
            1 for e in envelopes if e["suppressed_cooldown"]),
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else "genesis"),
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "plain_summary": (
            f"{len(envelopes)} watch delivery envelope(s) "
            f"planned for events "
            f"{receipt['event_names']}; no_change is quiet, "
            "encoded is not handed_off, received or acked, "
            "ack is never a fix, fixture is never live, "
            "and nothing has been sent."),
        "honesty": "planning sends nothing; delivery exists "
                   "only through an operator-injected "
                   "sender, targets are masked outside the "
                   "sender envelope, fixture delivery is "
                   "never live, and an acknowledgement is "
                   "never a fix",
    }
    plan["plan_receipt_sha256"] = _sha({
        "watch": plan["watch_receipt_sha256"],
        "envelopes": [e["envelope_sha256"]
                      for e in envelopes],
        "decisions": decisions,
        "policy": plan["policy"],
        "chain_head": plan["chain_head_sha256"]})
    return plan


def plan_alert_delivery_audit_watch_delivery(
        audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Plan watch-event envelopes; sends nothing.

    The watch receipt is hash-verified and its events
    re-derived before planning.  Deliverable events get one
    masked-target rendered envelope per enabled allowlisted
    channel accepting the event severity at/above the policy
    minimum; no_change is quiet and below-minimum events are
    named decisions.  Envelopes already delivered in the
    caller-owned prior delivery are marked duplicate, and
    envelopes inside the policy cooldown since the last prior
    attempt for the same event/channel/target are marked
    suppressed_cooldown; neither is re-sent.
    """
    return _plan_watch_delivery(
        audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now, clock=clock)


def deliver_alert_delivery_audit_watch(
        audit_watch_receipt: Any, policy: Any, *,
        authorized: bool = False,
        external_authorized: bool = False,
        sender: Any = None,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Attempt watch delivery via the injected sender only.

    Strict-bool authorization gates the sender; no sender, a
    raising sender or an invalid result is a named rung-down
    per envelope, never a claimed send.  Duplicate and
    cooldown-suppressed envelopes skip the sender.  Failed /
    nacked / rung-down attempts retry up to the policy
    max_attempts bound with exponential nominal backoff from
    the injected clock (no sleep, no scheduler claimed);
    exhausted failed/nacked envelopes dead-letter.  Sender
    proof levels stay distinct: handed_off and received are
    not acked, a legacy ``delivered`` is received-not-acked,
    only ``acked`` acks, and ack is never a fix.  A fixture
    policy with a live sender label is refused by name.
    Every outcome appends a hash-chained receipt carrying the
    masked target only.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    if sender is not None and not callable(sender):
        raise ValueError("sender must be a callable or None")
    plan = _plan_watch_delivery(
        audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now, clock=clock,
        include_target=True)
    bounds = plan["policy"]
    chain = _prior_watch_receipts(prior_receipts,
                                  prior_delivery)
    receipts = list(chain)
    outcomes: list[dict[str, Any]] = []
    retry_plan: list[dict[str, Any]] = []

    def record(envelope: dict, status: str, detail: str,
               attempt: int = 0, *,
               handed_off: bool = False,
               received: bool = False, acked: bool = False,
               evidence_label: Any = None,
               provider_ref: Any = None,
               retry_at: Any = None) -> dict:
        if len(receipts) >= MAX_ALERT_DELIVERY_RECEIPTS:
            raise ValueError(
                "watch delivery chain would exceed cap "
                f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused")
        level = ("acked" if acked else
                 "received" if received else
                 "handed_off" if handed_off else "encoded")
        body = {
            "format":
                ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT,
            "seq": len(receipts) + 1,
            "envelope_sha256": envelope["envelope_sha256"],
            "dedupe_key": envelope["dedupe_key"],
            "cooldown_key": envelope["cooldown_key"],
            "watch_receipt_sha256":
                envelope["watch_receipt_sha256"],
            "event_index": envelope["event_index"],
            "event": envelope["event"],
            "event_sha256": envelope["event_sha256"],
            "severity": envelope["severity"],
            "channel_id": envelope["channel_id"],
            "channel_kind": envelope["channel_kind"],
            "renderer": envelope["renderer"],
            "target_masked": envelope["target_masked"],
            "target_ref_sha256":
                envelope["target_ref_sha256"],
            "rendered_sha256": envelope["rendered_sha256"],
            "status": status, "detail": detail[:500],
            "attempt": attempt,
            "retry_at": retry_at,
            "evidence_label": evidence_label,
            "fixture": bool(envelope["fixture"]
                            or evidence_label == "fixture"),
            "live": status == "delivered_live"
                    and not envelope["fixture"],
            "proof": {"encoded": True,
                      "handed_off": handed_off,
                      "received": received, "acked": acked,
                      "level": level},
            "ack_is_not_fixed": True,
            "provider_ref": (str(provider_ref)[:256]
                             if provider_ref else None),
            "attempted_at": _watch_delivery_now(
                clock, now).isoformat(),
            "prev_receipt_sha256": (
                receipts[-1]["receipt_sha256"] if receipts
                else "genesis"),
        }
        receipt = {**body, "receipt_sha256": _sha(body)}
        receipts.append(receipt)
        return receipt

    def finish(envelope: dict, receipt: dict) -> None:
        outcomes.append({
            "envelope_sha256": envelope["envelope_sha256"],
            "channel_id": envelope["channel_id"],
            "event": envelope["event"],
            "severity": envelope["severity"],
            "target_masked": envelope["target_masked"],
            "status": receipt["status"],
            "detail": receipt["detail"],
            "attempts": receipt["attempt"],
            "proof_level": receipt["proof"]["level"],
            "evidence_label": receipt["evidence_label"],
            "live": receipt["live"],
            "fixture": receipt["fixture"],
            "receipt_sha256": receipt["receipt_sha256"]})

    for envelope in plan["envelopes"]:
        if envelope["duplicate_of_delivered"]:
            finish(envelope, record(
                envelope, "duplicate_skipped",
                "envelope already delivered in the prior "
                "delivery; sender not called again"))
            continue
        if envelope["suppressed_cooldown"]:
            finish(envelope, record(
                envelope, "suppressed_cooldown",
                "cooldown: prior attempt inside "
                f"{bounds['cooldown_s']}s cooldown until "
                f"{envelope['cooldown_until']}; sender "
                "not called"))
            continue
        if authorized is not True:
            finish(envelope, record(
                envelope, "blocked_unauthorized",
                "delivery requires authorized to be "
                "exactly True; sender not called"))
            continue
        if external_authorized is not True:
            finish(envelope, record(
                envelope,
                "blocked_external_authorization_required",
                "external delivery requires "
                "external_authorized to be exactly True; "
                "sender not called"))
            continue
        if sender is None:
            finish(envelope, record(
                envelope, "rung_down_no_sender_injected",
                "no sender injected: delivery rung is "
                "down, nothing was sent and nothing is "
                "claimed sent"))
            continue
        final = None
        for attempt in range(1, bounds["max_attempts"] + 1):
            sender_envelope = {
                k: v for k, v in envelope.items()
                if k not in ("duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
            sender_envelope["attempt"] = attempt
            try:
                result = sender(sender_envelope)
            except Exception as exc:  # named rung-down
                status = "rung_down_sender_exception"
                detail = (f"sender raised "
                          f"{type(exc).__name__}; nothing "
                          "is claimed sent")
                label = ("fixture" if bounds["fixture"]
                         else None)
                handed = received = acked = False
                provider_ref = None
            else:
                valid = isinstance(result, dict) \
                    and result.get("status") in (
                        "delivered", "handed_off",
                        "received", "acked", "nacked",
                        "failed") \
                    and result.get("evidence_label") in (
                        "live", "fixture")
                provider_ref = (result.get("provider_ref")
                                if valid else None)
                if valid and provider_ref is not None and (
                        not isinstance(provider_ref, str)
                        or len(provider_ref) > 256):
                    valid = False
                    provider_ref = None
                if valid:
                    try:
                        _refuse_secret_shaped(
                            provider_ref, "provider_ref")
                    except ValueError:
                        valid = False
                        provider_ref = None
                if not valid:
                    status = "rung_down_sender_result_invalid"
                    detail = (
                        "sender result must name status "
                        "delivered|handed_off|received|"
                        "acked|nacked|failed and "
                        "evidence_label live|fixture; "
                        "nothing is claimed sent")
                    label = ("fixture" if bounds["fixture"]
                             else None)
                    handed = received = acked = False
                elif bounds["fixture"] and result[
                        "evidence_label"] == "live":
                    status = "failed"
                    detail = ("fixture_as_live_refused: "
                              "fixture delivery is never "
                              "live; nothing is claimed "
                              "delivered live")
                    label = "fixture"
                    handed = received = acked = False
                    provider_ref = None
                else:
                    label = result["evidence_label"]
                    raw_detail = str(
                        result.get("detail") or "")
                    try:
                        _refuse_secret_shaped(
                            raw_detail, "sender detail")
                    except ValueError:
                        raw_detail = (
                            "detail withheld: secret-shaped")
                    sender_status = result["status"]
                    handed = sender_status in (
                        "handed_off", "received", "acked",
                        "delivered", "nacked")
                    received = sender_status in (
                        "received", "acked", "delivered",
                        "nacked")
                    acked = sender_status == "acked"
                    if sender_status in ("delivered",
                                         "acked"):
                        status = (
                            "delivered_live"
                            if label == "live"
                            else "delivered_fixture")
                    else:
                        status = sender_status
                    detail = raw_detail or (
                        f"sender reported {sender_status}")
                    if label == "fixture" and status == \
                            "delivered_fixture":
                        detail += ("; fixture delivery is "
                                   "not live delivery")
                    if acked:
                        detail += ("; ack is not a fix")
            retryable = status in (
                "failed", "nacked",
                "rung_down_sender_exception",
                "rung_down_sender_result_invalid")
            retry_at = None
            if retryable and attempt < bounds["max_attempts"]:
                backoff = bounds["retry_backoff_s"] * (
                    2 ** (attempt - 1))
                retry_at = (_watch_delivery_now(clock, now)
                            + timedelta(seconds=backoff)
                            ).isoformat()
                retry_plan.append({
                    "envelope_sha256":
                        envelope["envelope_sha256"],
                    "channel_id": envelope["channel_id"],
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "backoff_s": backoff,
                    "retry_at": retry_at})
            final = record(
                envelope, status, detail, attempt,
                handed_off=handed, received=received,
                acked=acked, evidence_label=label,
                provider_ref=provider_ref,
                retry_at=retry_at)
            if not retryable:
                break
            if attempt == bounds["max_attempts"] \
                    and bounds["max_attempts"] > 1 \
                    and status in ("failed", "nacked"):
                final = record(
                    envelope, "dead_letter",
                    "bounded attempts exhausted "
                    f"({bounds['max_attempts']}); "
                    "dead-lettered, ack is not fixed and "
                    "nothing is claimed delivered",
                    attempt, handed_off=handed,
                    received=received,
                    evidence_label=label)
        finish(envelope, final)
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
    delivered_live = counts.get("delivered_live", 0)
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action": "alert_delivery_audit_watch_deliver",
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": _watch_delivery_now(
            clock, now).isoformat(),
        "watch_receipt_sha256":
            plan["watch_receipt_sha256"],
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "event_names": plan["event_names"],
        "decisions": plan["decisions"],
        "authorized": authorized,
        "external_authorized": external_authorized,
        "sender_injected": sender is not None,
        "policy": bounds,
        "delivery": (
            "delivered_live_via_injected_sender"
            if delivered_live else
            "no_live_delivery_claimed"),
        "live_deliveries": delivered_live,
        "fixture_deliveries": counts.get(
            "delivered_fixture", 0),
        "partial_delivery": partial,
        "retry_plan": retry_plan,
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "outcome_counts": counts,
        "outcomes": outcomes,
        "receipts": receipts,
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            receipts[-1]["receipt_sha256"] if receipts
            else "genesis"),
        "authority": "none: unkeyed hash receipts over "
                     "sender-reported outcomes, not a "
                     "signature and not live-delivery proof "
                     "beyond the sender label",
        "plain_summary": (
            f"audit watch delivery: "
            f"{counts or 'no envelopes'} for events "
            f"{plan['event_names']}"
            f"{' partial' if partial else ''}; encoded "
            "is not handed_off, received or acked, ack "
            "is never a fix, fixture is never live."),
        "honesty": "the organ sends nothing itself; live "
                   "delivery is claimed only for a sender "
                   "result labelled live on a non-fixture "
                   "policy, fixture delivery stays fixture, "
                   "blocked/suppressed/rung-down envelopes "
                   "were not sent, and retry times are "
                   "nominal (no sleep, no scheduler)",
    }
    report["report_receipt_sha256"] = _sha({
        "plan": report["plan_receipt_sha256"],
        "outcomes": outcomes,
        "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": report["chain_head_sha256"]})
    return report


def verify_alert_delivery_audit_watch_delivery(
        report: Any, audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a watch-delivery report; forged claims refused.

    Recomputes the receipt chain (proof levels, fixture/live
    consistency), envelope hashes (hardened and legacy #164
    bodies), outcome counts, partial flag, retry bound and
    report receipt; a fixture-as-live, ack-as-fixed or signed/
    authenticated claim, or any hash mismatch, is refused by
    name.  When the watch receipt and policy ride along, the
    envelopes and decisions are re-derived from them and must
    match the report's receipts.
    """
    _refuse_secret_shaped(report, "watch delivery report")
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "watch delivery verify needs a report "
                "object or its JSON") from None
    if not isinstance(report, dict) or report.get(
            "format") != \
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "watch delivery verify needs a "
            f"{ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report")
    for claim in ("signed", "authenticated", "signature",
                  "authority_granted", "fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim):
            raise ValueError(
                f"forged authority: watch delivery reports "
                f"carry no {claim!r} claim; receipts are "
                "unkeyed hashes, not signatures, and ack "
                "is never a fix")
    if report.get("ack_is_not_fixed") is False:
        raise ValueError(
            "ack-as-fixed: watch delivery ack_is_not_fixed "
            "must never be false; refused")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        raise ValueError(
            "forged authority: watch delivery authority "
            "must read 'none: ...'")
    chain = _verify_watch_delivery_chain(
        report.get("receipts"))
    for receipt in chain:
        legacy_body = {
            "format":
                ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
            "watch_receipt_sha256":
                receipt.get("watch_receipt_sha256"),
            "event_index": receipt.get("event_index"),
            "event": receipt.get("event"),
            "event_sha256": receipt.get("event_sha256"),
            "severity": receipt.get("severity"),
            "channel_id": receipt.get("channel_id"),
            "channel_kind": receipt.get("channel_kind"),
            "target_ref_sha256":
                receipt.get("target_ref_sha256"),
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True,
        }
        hardened_body = {
            **legacy_body,
            "renderer": receipt.get("renderer"),
            "target_masked": receipt.get("target_masked"),
            "rendered_sha256":
                receipt.get("rendered_sha256"),
            "dedupe_key": receipt.get("dedupe_key"),
            "cooldown_key": receipt.get("cooldown_key"),
            "fixture": receipt.get("fixture"),
        }
        # Key order differs from construction; _sha is over
        # canonical JSON, and the hardened body inserts the
        # extra keys before the ack/fixture flags exactly as
        # a set -- rebuild in construction order instead.
        hardened_body = {
            "format": legacy_body["format"],
            "watch_receipt_sha256":
                legacy_body["watch_receipt_sha256"],
            "event_index": legacy_body["event_index"],
            "event": legacy_body["event"],
            "event_sha256": legacy_body["event_sha256"],
            "severity": legacy_body["severity"],
            "channel_id": legacy_body["channel_id"],
            "channel_kind": legacy_body["channel_kind"],
            "renderer": receipt.get("renderer"),
            "target_masked": receipt.get("target_masked"),
            "target_ref_sha256":
                legacy_body["target_ref_sha256"],
            "rendered_sha256":
                receipt.get("rendered_sha256"),
            "dedupe_key": receipt.get("dedupe_key"),
            "cooldown_key": receipt.get("cooldown_key"),
            "fixture": receipt.get("fixture"),
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True,
        }
        # A fixture-labelled receipt may carry fixture=True
        # from the sender label while the envelope fixture
        # flag was False; accept that re-derivation too.
        alt_body = dict(hardened_body, fixture=False)
        if receipt["envelope_sha256"] not in (
                _sha(legacy_body), _sha(hardened_body),
                _sha(alt_body)):
            raise ValueError(
                "watch delivery envelope hash mismatch; "
                "refused")
        if receipt.get("event") not in \
                ALERT_DELIVERY_AUDIT_WATCH_EVENTS \
                or receipt.get("event") == "no_change":
            raise ValueError(
                "watch delivery receipt event outside the "
                "deliverable vocabulary; no_change is quiet")
        label = receipt.get("evidence_label")
        if receipt["status"] == "delivered_live" \
                and label != "live":
            raise ValueError(
                "fixture-as-live: delivered_live without a "
                "live evidence label; refused")
        if receipt["status"] == "delivered_fixture" \
                and label != "fixture":
            raise ValueError(
                "delivered_fixture without a fixture label; "
                "refused")
        if receipt.get("fixture") and receipt.get("live"):
            raise ValueError(
                "fixture-as-live: fixture receipt claiming "
                "live; refused")
        proof = receipt.get("proof")
        if proof is not None:
            if not isinstance(proof, dict) \
                    or proof.get("encoded") is not True \
                    or proof.get("level") not in \
                    WATCH_DELIVERY_PROOF_LEVELS:
                raise ValueError(
                    "watch delivery proof inconsistent; "
                    "encoded is the floor, refused")
            if proof.get("acked") and not (
                    proof.get("handed_off")
                    and proof.get("received")):
                raise ValueError(
                    "acked proof without handed_off+"
                    "received; proof levels are distinct, "
                    "refused")
            expected_level = (
                "acked" if proof.get("acked") else
                "received" if proof.get("received") else
                "handed_off" if proof.get("handed_off")
                else "encoded")
            if proof.get("level") != expected_level:
                raise ValueError(
                    "watch delivery proof level disagrees "
                    "with its flags; refused")
            if receipt["status"] in (
                    "duplicate_skipped",
                    "suppressed_cooldown",
                    "blocked_unauthorized",
                    "blocked_external_authorization_required",
                    "rung_down_no_sender_injected") and (
                    proof.get("handed_off")
                    or proof.get("received")
                    or proof.get("acked")):
                raise ValueError(
                    "unsent receipt claiming handed_off/"
                    "received/acked proof; refused")
        attempt = receipt.get("attempt")
        if attempt is not None and (
                isinstance(attempt, bool)
                or not isinstance(attempt, int)
                or not 0 <= attempt
                <= MAX_WATCH_DELIVERY_ATTEMPTS):
            raise ValueError(
                "watch delivery attempt outside the "
                "bounded retry vocabulary; refused")
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        raise ValueError("watch delivery outcomes missing")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) \
                or outcome.get("status") not in \
                ALERT_DELIVERY_STATUSES:
            raise ValueError(
                "watch delivery outcome outside the closed "
                "status vocabulary; refused")
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("fixture") and outcome.get("live"):
            raise ValueError(
                "fixture-as-live outcome; refused")
    if report.get("outcome_counts") != counts \
            or report.get("live_deliveries") != counts.get(
                "delivered_live", 0) \
            or report.get("fixture_deliveries") != \
            counts.get("delivered_fixture", 0):
        raise ValueError(
            "watch delivery counts disagree with outcomes; "
            "refused")
    expected_delivery = (
        "delivered_live_via_injected_sender"
        if counts.get("delivered_live") else
        "no_live_delivery_claimed")
    if report.get("delivery") != expected_delivery:
        raise ValueError(
            "watch delivery claim disagrees with outcomes; "
            "a live claim without live outcomes is forged")
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    if "partial_delivery" in report and report.get(
            "partial_delivery") is not partial:
        raise ValueError(
            "watch delivery partial flag disagrees with "
            "outcomes; refused")
    retry_plan = report.get("retry_plan") or []
    if not isinstance(retry_plan, list) or len(retry_plan) \
            > MAX_ALERT_ENVELOPES * \
            MAX_WATCH_DELIVERY_ATTEMPTS:
        raise ValueError(
            "watch delivery retry plan outside bounds; "
            "refused")
    chain_head = (chain[-1]["receipt_sha256"] if chain
                  else "genesis")
    if report.get("chain_head_sha256") != chain_head:
        raise ValueError(
            "watch delivery chain head mismatch; refused")
    hardened_receipt = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": chain_head})
    legacy_receipt = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "chain_head": chain_head})
    if report.get("report_receipt_sha256") not in (
            hardened_receipt, legacy_receipt):
        raise ValueError(
            "watch delivery report receipt mismatch; a "
            "tampered report is refused")
    rederived = False
    if audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            raise ValueError(
                "watch delivery re-derivation needs both "
                "the audit_watch_receipt and the "
                "delivery_policy; one alone proves "
                "nothing")
        plan = plan_alert_delivery_audit_watch_delivery(
            audit_watch_receipt, policy,
            prior_receipts=prior_receipts,
            prior_delivery=prior_delivery,
            now=now, clock=clock)
        if plan["watch_receipt_sha256"] != report.get(
                "watch_receipt_sha256"):
            raise ValueError(
                "watch delivery watch receipt mismatch; "
                "refused")
        planned = {e["envelope_sha256"]
                   for e in plan["envelopes"]}
        outcome_hashes = {o.get("envelope_sha256")
                          for o in outcomes}
        if outcome_hashes != planned:
            raise ValueError(
                "watch delivery outcomes do not re-derive "
                "from watch receipt + policy; refused")
        if report.get("decisions") is not None and \
                report["decisions"] != plan["decisions"]:
            raise ValueError(
                "watch delivery decisions do not "
                "re-derive; refused")
        rederived = True
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_verify",
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "valid": True,
        "rederived_envelopes": rederived,
        "live_deliveries": counts.get("delivered_live", 0),
        "fixture_deliveries":
            counts.get("delivered_fixture", 0),
        "partial_delivery": partial,
        "outcome_counts": counts,
        "chain_head_sha256": chain_head,
        "authority": "none: recomputation proves internal "
                     "consistency only, not signature or "
                     "live delivery beyond sender labels",
        "plain_summary": (
            "audit watch delivery report recomputes: "
            f"{counts or 'no envelopes'}; encoded is not "
            "handed_off, received or acked, fixture is "
            "never live, ack is not a fix and no "
            "authority is minted."),
    }


# --- Watch-delivery hardening audit successor (stacked on
# #182).  Read-only audit that verifies the hardening
# semantics themselves -- cooldown suppression correctness,
# bounded retry / injected-clock arithmetic, masked-target
# renderers with no raw echo, proof-level ordering
# (encoded != handed_off != received != acked), fixture
# capped below live, and ack never counted as fixed -- over
# a caller-owned watch-delivery report.  Distinct action
# names (..._hardening_audit / ..._hardening_audit_verify)
# avoid collision with the parallel #173 delivery-audit /
# #178 audit-watch chain on #164, which audits the
# unhardened delivery shape.  The audit sends nothing,
# appends nothing and mints no authority: findings are a
# closed vocabulary, secret-shaped evidence is a finding by
# code only (never echoed), and the audit receipt is an
# unkeyed sha256 consistency hash, not authenticity.

ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-audit/1")
WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS = {
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
    "raw_target_in_report": "critical",
    "masked_target_raw_echo": "critical",
    "secret_or_path_present": "critical",
    "forged_authority_claim": "critical",
    "receipt_chain_broken": "critical",
    "duplicate_resent": "critical",
    "cooldown_violation_sender_called": "high",
    "cooldown_suppression_unjustified": "high",
    "retry_bound_exceeded": "high",
    "retry_clock_inconsistent": "high",
    "retry_plan_mismatch": "high",
    "dead_letter_missing": "high",
    "dead_letter_without_exhaustion": "high",
    "proof_level_ordering_violation": "high",
    "renderer_mismatch": "high",
    "masked_target_mismatch": "high",
    "envelope_hash_mismatch": "high",
    "envelopes_do_not_rederive": "high",
    "rederive_inputs_refused": "high",
    "report_receipt_mismatch": "high",
    "chain_head_mismatch": "high",
    "outcome_counts_mismatch": "high",
    "partial_delivery_mismatch": "high",
    "bounds_outside_vocabulary": "high",
    "attempt_sequence_inconsistent": "medium",
    "clock_regression": "medium",
    "suppressed_without_reason": "medium",
    "legacy_receipt_unhardened": "medium",
    "rendered_hash_missing": "medium",
}
_HARDENING_UNSENT_STATUSES = frozenset({
    "duplicate_skipped", "suppressed_cooldown",
    "blocked_unauthorized",
    "blocked_external_authorization_required",
    "rung_down_no_sender_injected"})
_HARDENING_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _hardening_finding(findings: list, code: str, *,
                       envelope: Any = None,
                       channel: Any = None) -> None:
    findings.append({
        "code": code,
        "severity":
            WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS[code],
        "envelope_sha256": envelope if isinstance(
            envelope, str) and re.fullmatch(
                r"[0-9a-f]{64}", envelope) else None,
        "channel_id": channel if isinstance(
            channel, str) and re.fullmatch(
                r"[A-Za-z0-9_.\-]{1,64}", channel)
            else None})


def _hardening_raw_target_present(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            key == "target_ref"
            or _hardening_raw_target_present(item)
            for key, item in value.items())
    if isinstance(value, list):
        return any(_hardening_raw_target_present(item)
                   for item in value)
    return False


def _hardening_envelope_hashes(receipt: dict) -> tuple:
    legacy_body = {
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "event_index": receipt.get("event_index"),
        "event": receipt.get("event"),
        "event_sha256": receipt.get("event_sha256"),
        "severity": receipt.get("severity"),
        "channel_id": receipt.get("channel_id"),
        "channel_kind": receipt.get("channel_kind"),
        "target_ref_sha256":
            receipt.get("target_ref_sha256"),
        "ack_is_not_fixed": True,
        "fixture_is_not_live": True,
    }
    hardened_body = {
        "format": legacy_body["format"],
        "watch_receipt_sha256":
            legacy_body["watch_receipt_sha256"],
        "event_index": legacy_body["event_index"],
        "event": legacy_body["event"],
        "event_sha256": legacy_body["event_sha256"],
        "severity": legacy_body["severity"],
        "channel_id": legacy_body["channel_id"],
        "channel_kind": legacy_body["channel_kind"],
        "renderer": receipt.get("renderer"),
        "target_masked": receipt.get("target_masked"),
        "target_ref_sha256":
            legacy_body["target_ref_sha256"],
        "rendered_sha256": receipt.get("rendered_sha256"),
        "dedupe_key": receipt.get("dedupe_key"),
        "cooldown_key": receipt.get("cooldown_key"),
        "fixture": receipt.get("fixture"),
        "ack_is_not_fixed": True,
        "fixture_is_not_live": True,
    }
    return (_sha(legacy_body), _sha(hardened_body),
            _sha(dict(hardened_body, fixture=False)))


def audit_alert_delivery_audit_watch_delivery_hardening(
        report: Any, audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Audit hardening semantics of a watch-delivery report.

    Read-only: recomputes the receipt chain and envelope
    hashes, then verifies cooldown suppression was justified
    (and that no sender attempt landed inside a cooldown
    window), retry attempts stayed inside the sealed bound
    with exponential backoff arithmetic stamped from the
    injected clock, masked targets carry no raw echo and
    renderers match the per-kind map, proof levels are
    ordered encoded <= handed_off <= received <= acked with
    status-consistent levels, fixture is capped below live,
    and ack is never counted as fixed.  With the watch
    receipt + policy the envelopes are re-derived and the
    masked target / renderer / rendered hash must match.
    Findings are closed-vocabulary; the receipt is an
    unkeyed consistency hash, not authenticity.
    """
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening audit needs a watch delivery "
                "report object or its JSON") from None
    if not isinstance(report, dict) or report.get(
            "format") != \
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening audit needs a "
            f"{ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; no report is invented")
    findings: list[dict[str, Any]] = []

    def find(code, **kw):
        _hardening_finding(findings, code, **kw)

    try:
        _refuse_secret_shaped(report, "watch delivery report")
    except ValueError:
        # Finding by code only; no field of the report is
        # echoed into the audit output beyond hashes/counts.
        find("secret_or_path_present")
    if _hardening_raw_target_present(report):
        find("raw_target_in_report")
    for claim in ("signed", "authenticated", "signature",
                  "authority_granted", "fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim):
            find("forged_authority_claim")
    if report.get("ack_is_not_fixed") is not True:
        find("ack_counted_as_fixed")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        find("forged_authority_claim")
    # Sealed bounds ride the report policy; out-of-vocabulary
    # bounds are a finding and the audit falls back to the
    # hard caps, never to a wider caller claim.
    bounds = report.get("policy") \
        if isinstance(report.get("policy"), dict) else {}
    cooldown_s = bounds.get("cooldown_s", 0)
    max_attempts = bounds.get("max_attempts", 1)
    backoff_s = bounds.get("retry_backoff_s", 60)
    fixture_policy = bounds.get("fixture", False)
    bounds_ok = (
        isinstance(cooldown_s, int)
        and not isinstance(cooldown_s, bool)
        and 0 <= cooldown_s <= MAX_WATCH_DELIVERY_COOLDOWN_S
        and isinstance(max_attempts, int)
        and not isinstance(max_attempts, bool)
        and 1 <= max_attempts <= MAX_WATCH_DELIVERY_ATTEMPTS
        and isinstance(backoff_s, int)
        and not isinstance(backoff_s, bool)
        and 0 <= backoff_s <= MAX_WATCH_DELIVERY_BACKOFF_S
        and isinstance(fixture_policy, bool))
    if not bounds_ok:
        find("bounds_outside_vocabulary")
        cooldown_s = cooldown_s if isinstance(
            cooldown_s, int) and not isinstance(
                cooldown_s, bool) and 0 <= cooldown_s \
            <= MAX_WATCH_DELIVERY_COOLDOWN_S else 0
        max_attempts = max_attempts if isinstance(
            max_attempts, int) and not isinstance(
                max_attempts, bool) and 1 <= max_attempts \
            <= MAX_WATCH_DELIVERY_ATTEMPTS \
            else MAX_WATCH_DELIVERY_ATTEMPTS
        backoff_s = backoff_s if isinstance(
            backoff_s, int) and not isinstance(
                backoff_s, bool) and 0 <= backoff_s \
            <= MAX_WATCH_DELIVERY_BACKOFF_S else 60
        fixture_policy = fixture_policy is True
    try:
        chain = _verify_watch_delivery_chain(
            report.get("receipts"))
    except ValueError:
        # Chain broken is itself critical, but the audit
        # still names the semantic violations in the raw
        # rows (proof ordering, fixture-as-live, masking)
        # instead of hiding them behind the hash failure.
        raw = report.get("receipts")
        chain = [r for r in raw if isinstance(r, dict)] \
            if isinstance(raw, list) else []
        find("receipt_chain_broken")
    chain_head = (chain[-1]["receipt_sha256"] if chain
                  else "genesis")
    if report.get("chain_head_sha256") != chain_head:
        find("chain_head_mismatch")
    prior_count = report.get("prior_receipts")
    if not isinstance(prior_count, int) \
            or isinstance(prior_count, bool) \
            or not 0 <= prior_count <= len(chain):
        prior_count = 0
        if chain:
            find("outcome_counts_mismatch")
    new_receipts = chain[prior_count:]
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        outcomes = []
        find("outcome_counts_mismatch")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            find("outcome_counts_mismatch")
            continue
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("fixture") and outcome.get("live"):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if fixture_policy and outcome.get("live"):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        masked = outcome.get("target_masked")
        if masked is not None and (
                not isinstance(masked, str)
                or "***" not in masked):
            find("masked_target_raw_echo",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
    if report.get("outcome_counts") != counts \
            or report.get("live_deliveries") != counts.get(
                "delivered_live", 0) \
            or report.get("fixture_deliveries") != \
            counts.get("delivered_fixture", 0):
        find("outcome_counts_mismatch")
    if fixture_policy and counts.get("delivered_live"):
        find("fixture_as_live")
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    if "partial_delivery" in report and report.get(
            "partial_delivery") is not partial:
        find("partial_delivery_mismatch")
    retry_plan = report.get("retry_plan") or []
    if not isinstance(retry_plan, list):
        retry_plan = []
        find("retry_plan_mismatch")
    expected_receipt = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": chain_head})
    legacy_receipt = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "chain_head": chain_head})
    if report.get("report_receipt_sha256") not in (
            expected_receipt, legacy_receipt):
        find("report_receipt_mismatch")
    # Per-receipt hardening semantics over the whole chain
    # (prior receipts are evidence too), with cooldown /
    # duplicate judgement on the new receipts only.
    delivered_before: set = set()
    last_attempt: dict[Any, tuple] = {}
    previous_at: datetime | None = None
    attempts_by_envelope: dict[Any, list] = {}
    for index, receipt in enumerate(chain):
        env = receipt.get("envelope_sha256")
        channel = receipt.get("channel_id")
        status = receipt.get("status")
        is_new = index >= prior_count
        if receipt.get("envelope_sha256") not in \
                _hardening_envelope_hashes(receipt):
            find("envelope_hash_mismatch", envelope=env,
                 channel=channel)
        hardened = all(receipt.get(field) is not None
                       for field in ("renderer",
                                     "target_masked",
                                     "rendered_sha256",
                                     "cooldown_key"))
        if not hardened:
            find("legacy_receipt_unhardened", envelope=env,
                 channel=channel)
        else:
            if receipt.get("renderer") != \
                    WATCH_DELIVERY_RENDERERS.get(
                        receipt.get("channel_kind")):
                find("renderer_mismatch", envelope=env,
                     channel=channel)
            masked = receipt.get("target_masked")
            if not isinstance(masked, str) \
                    or "***" not in masked:
                find("masked_target_raw_echo", envelope=env,
                     channel=channel)
            if not isinstance(
                    receipt.get("rendered_sha256"), str) \
                    or not re.fullmatch(
                        r"[0-9a-f]{64}",
                        receipt["rendered_sha256"]):
                find("rendered_hash_missing", envelope=env,
                     channel=channel)
        for text_field in ("detail", "provider_ref"):
            text = receipt.get(text_field)
            if isinstance(text, str) and (
                    _HARDENING_EMAIL_RE.search(text)
                    or re.search(
                        r"https?://\S+/\S", text)):
                find("masked_target_raw_echo", envelope=env,
                     channel=channel)
                break
        detail = receipt.get("detail")
        if isinstance(detail, str) and re.search(
                r"(?i)\b(marked|counted as|is|was) fixed\b",
                detail):
            find("ack_counted_as_fixed", envelope=env,
                 channel=channel)
        # Proof ordering: acked => received => handed_off
        # => encoded, level derived from flags, and the
        # status may not claim more proof than it carries.
        proof = receipt.get("proof")
        if not isinstance(proof, dict) \
                or proof.get("encoded") is not True:
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
            proof = proof if isinstance(proof, dict) else {}
        handed = proof.get("handed_off") is True
        received = proof.get("received") is True
        acked = proof.get("acked") is True
        if (acked and not received) \
                or (received and not handed):
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        level = ("acked" if acked else
                 "received" if received else
                 "handed_off" if handed else "encoded")
        if proof.get("level") != level:
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        if status in _HARDENING_UNSENT_STATUSES and (
                handed or received or acked):
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        if status in ("delivered_live",
                      "delivered_fixture") and not received:
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        if status == "handed_off" and level != "handed_off":
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        if status == "received" and level != "received":
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        if status in ("nacked", "dead_letter") and acked:
            find("proof_level_ordering_violation",
                 envelope=env, channel=channel)
        # Fixture capped below live at every row.
        if receipt.get("fixture") and receipt.get("live"):
            find("fixture_as_live", envelope=env,
                 channel=channel)
        if status == "delivered_live" and (
                receipt.get("evidence_label") != "live"
                or receipt.get("fixture")):
            find("fixture_as_live", envelope=env,
                 channel=channel)
        if fixture_policy and receipt.get("live"):
            find("fixture_as_live", envelope=env,
                 channel=channel)
        try:
            at = _parse_time(receipt.get("attempted_at"))
        except (ValueError, TypeError):
            at = None
        if at is not None and previous_at is not None \
                and at < previous_at:
            find("clock_regression", envelope=env,
                 channel=channel)
        if at is not None:
            previous_at = at
        attempt = receipt.get("attempt")
        if status in _WATCH_ATTEMPT_STATUSES:
            if is_new and status != "dead_letter":
                attempts_by_envelope.setdefault(
                    env, []).append(receipt)
                if env in delivered_before:
                    find("duplicate_resent", envelope=env,
                         channel=channel)
                key = receipt.get("cooldown_key")
                prior = last_attempt.get(key)
                if cooldown_s > 0 and prior is not None \
                        and prior[1] != env and at is not None \
                        and 0 <= (at - prior[0]
                                  ).total_seconds() \
                        < cooldown_s:
                    find("cooldown_violation_sender_called",
                         envelope=env, channel=channel)
            if at is not None:
                last_attempt[receipt.get("cooldown_key")] = (
                    at, env)
        if status == "suppressed_cooldown" and is_new:
            if not isinstance(detail, str) \
                    or "cooldown" not in detail:
                find("suppressed_without_reason",
                     envelope=env, channel=channel)
            prior = last_attempt.get(
                receipt.get("cooldown_key"))
            justified = bool(
                cooldown_s > 0 and prior is not None
                and at is not None
                and 0 <= (at - prior[0]).total_seconds()
                < cooldown_s)
            if not justified:
                find("cooldown_suppression_unjustified",
                     envelope=env, channel=channel)
            if handed or received or acked:
                find("cooldown_violation_sender_called",
                     envelope=env, channel=channel)
        if status in ("delivered_live",
                      "delivered_fixture") and not is_new:
            delivered_before.add(env)
    # Bounded retry: contiguous attempts inside the bound,
    # retry_at = attempted_at + backoff * 2**(attempt-1),
    # retry_plan rows matching receipts, dead-letter exactly
    # on exhausted failed/nacked when the bound allows retry.
    plan_rows = {}
    for row in retry_plan:
        if isinstance(row, dict):
            plan_rows[(row.get("envelope_sha256"),
                       row.get("attempt"))] = row
    retry_rows_expected = 0
    for env, rows in attempts_by_envelope.items():
        channel = rows[0].get("channel_id")
        numbers = [r.get("attempt") for r in rows]
        if numbers != list(range(1, len(rows) + 1)):
            find("attempt_sequence_inconsistent",
                 envelope=env, channel=channel)
        if len(rows) > max_attempts or any(
                isinstance(n, int) and n > max_attempts
                for n in numbers):
            find("retry_bound_exceeded", envelope=env,
                 channel=channel)
        for receipt in rows:
            attempt = receipt.get("attempt")
            retryable = receipt.get("status") in (
                "failed", "nacked",
                "rung_down_sender_exception",
                "rung_down_sender_result_invalid")
            if retryable and isinstance(attempt, int) \
                    and attempt < max_attempts:
                retry_rows_expected += 1
                backoff = backoff_s * (2 ** (attempt - 1))
                try:
                    at = _parse_time(
                        receipt.get("attempted_at"))
                    retry_at = _parse_time(
                        receipt.get("retry_at"))
                except (ValueError, TypeError):
                    find("retry_clock_inconsistent",
                         envelope=env, channel=channel)
                    continue
                if retry_at != at + timedelta(
                        seconds=backoff):
                    find("retry_clock_inconsistent",
                         envelope=env, channel=channel)
                row = plan_rows.get((env, attempt))
                if row is None or row.get(
                        "backoff_s") != backoff \
                        or row.get("next_attempt") \
                        != attempt + 1 \
                        or row.get("retry_at") != receipt.get(
                            "retry_at"):
                    find("retry_plan_mismatch",
                         envelope=env, channel=channel)
            elif receipt.get("retry_at") is not None:
                find("retry_clock_inconsistent",
                     envelope=env, channel=channel)
        finals = [r for r in new_receipts
                  if r.get("envelope_sha256") == env]
        exhausted = bool(
            rows and len(rows) >= max_attempts
            and rows[-1].get("status") in (
                "failed", "nacked"))
        dead = [r for r in finals
                if r.get("status") == "dead_letter"]
        if exhausted and max_attempts > 1 and not dead:
            find("dead_letter_missing", envelope=env,
                 channel=channel)
        if dead and not exhausted:
            find("dead_letter_without_exhaustion",
                 envelope=env, channel=channel)
    if len(retry_plan) != retry_rows_expected:
        find("retry_plan_mismatch")
    # Optional re-derivation: masked target, renderer and
    # rendered hash must match the plan re-derived from the
    # hash-verified watch receipt + allowlist policy.
    rederived = False
    if audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            find("rederive_inputs_refused")
        else:
            try:
                plan = \
                    plan_alert_delivery_audit_watch_delivery(
                        audit_watch_receipt, policy,
                        prior_receipts=(
                            prior_receipts
                            if prior_receipts is not None
                            or prior_delivery is not None
                            else chain[:prior_count]),
                        prior_delivery=prior_delivery,
                        now=now, clock=clock)
            except ValueError:
                find("rederive_inputs_refused")
            else:
                planned = {e["envelope_sha256"]: e
                           for e in plan["envelopes"]}
                outcome_hashes = {
                    o.get("envelope_sha256")
                    for o in outcomes
                    if isinstance(o, dict)}
                if outcome_hashes != set(planned):
                    find("envelopes_do_not_rederive")
                for receipt in new_receipts:
                    envelope = planned.get(
                        receipt.get("envelope_sha256"))
                    if envelope is None:
                        continue
                    if receipt.get("target_masked") != \
                            envelope["target_masked"] \
                            or receipt.get("renderer") != \
                            envelope["renderer"] \
                            or receipt.get(
                                "rendered_sha256") != \
                            envelope["rendered_sha256"] \
                            or receipt.get(
                                "cooldown_key") != \
                            envelope["cooldown_key"]:
                        find("masked_target_mismatch",
                             envelope=receipt.get(
                                 "envelope_sha256"),
                             channel=receipt.get(
                                 "channel_id"))
                rederived = True
    severity_counts: dict[str, int] = {}
    for finding in findings:
        severity_counts[finding["severity"]] = \
            severity_counts.get(finding["severity"], 0) + 1
    audit_core = {
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit",
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            report.get("watch_receipt_sha256"),
        "chain_head_sha256": chain_head,
        "receipts_total": len(chain),
        "prior_receipts": prior_count,
        "outcomes_total": len(outcomes),
        "outcome_counts": counts,
        "partial_delivery": partial,
        "bounds": {"cooldown_s": cooldown_s,
                   "max_attempts": max_attempts,
                   "retry_backoff_s": backoff_s,
                   "fixture": fixture_policy},
        "rederived_envelopes": rederived,
        "findings": findings,
        "severity_counts": severity_counts,
        "clean": not findings,
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: read-only hardening audit; "
                     "unkeyed sha256 consistency only, not "
                     "authenticity, not live-delivery proof "
                     "beyond sender labels, ack is not a "
                     "fix and fixture is not live",
    }
    receipt_out = {**audit_core,
                   "audit_receipt_sha256": _sha(audit_core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt_out,
            "hardening_audit_receipt": receipt_out,
            "plain_summary": (
                "watch delivery hardening audit: "
                f"{len(findings)} finding(s) "
                f"{severity_counts or 'clean'}; cooldown/"
                "retry/masking/proof-ordering verified "
                "read-only, encoded is not handed_off, "
                "received or acked, fixture is never "
                "live, ack is never a fix, audit sends "
                "nothing."),
            "honesty": "the audit recomputes caller-owned "
                       "evidence only; a clean audit proves "
                       "internal consistency of the "
                       "hardening semantics, not that a "
                       "sender told the truth or that any "
                       "external system received anything"}


def verify_alert_delivery_audit_watch_delivery_hardening_audit(
        audit_receipt: Any, report: Any = None,
        audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-audit receipt; forgery refused.

    Hash, closed finding vocabulary/severities, claim fields
    and severity counts are recomputed; when the delivery
    report rides along the audit is re-run and findings must
    match exactly.
    """
    if isinstance(audit_receipt, str):
        try:
            audit_receipt = json.loads(audit_receipt)
        except ValueError:
            raise ValueError(
                "hardening audit verify needs an audit "
                "receipt object or its JSON") from None
    if isinstance(audit_receipt, dict) and isinstance(
            audit_receipt.get("hardening_audit_receipt"),
            dict):
        audit_receipt = audit_receipt[
            "hardening_audit_receipt"]
    if not isinstance(audit_receipt, dict) \
            or audit_receipt.get("format") != \
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT:
        raise ValueError(
            "hardening audit verify needs a "
            f"{ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT} "
            "receipt; nothing is trusted without it")
    _refuse_secret_shaped(audit_receipt,
                          "hardening audit receipt")
    findings: list[str] = []
    core = {k: v for k, v in audit_receipt.items()
            if k not in ("audit_receipt_sha256", "ok",
                         "organ", "hardening_audit_receipt",
                         "plain_summary", "honesty")}
    if _sha(core) != audit_receipt.get(
            "audit_receipt_sha256"):
        findings.append("audit_receipt_hash_mismatch")
    for claim in ("fixed_claimed", "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if audit_receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    if audit_receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    authority = audit_receipt.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        findings.append("forged_authority_claim")
    rows = audit_receipt.get("findings")
    if not isinstance(rows, list):
        findings.append("findings_not_a_list")
        rows = []
    severity_counts: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("code") \
                not in WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS:
            findings.append("finding_outside_vocabulary")
            continue
        if row.get("severity") != \
                WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS[
                    row["code"]]:
            findings.append("finding_severity_forged")
        severity_counts[row["severity"]] = \
            severity_counts.get(row["severity"], 0) + 1
    if audit_receipt.get("severity_counts") != \
            severity_counts:
        findings.append("severity_counts_mismatch")
    if audit_receipt.get("clean") is not (not rows):
        findings.append("clean_claim_mismatch")
    if report not in (None, ""):
        reaudit = \
            audit_alert_delivery_audit_watch_delivery_hardening(
                report,
                audit_watch_receipt=audit_watch_receipt,
                policy=policy,
                prior_receipts=prior_receipts,
                prior_delivery=prior_delivery,
                now=now, clock=clock)
        if reaudit["findings"] != rows or reaudit[
                "report_receipt_sha256"] != audit_receipt.get(
                    "report_receipt_sha256"):
            findings.append("reaudit_findings_mismatch")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_verify",
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT,
        "valid": not findings,
        "findings": findings,
        "audit_findings": rows,
        "severity_counts": severity_counts,
        "clean": audit_receipt.get("clean"),
        "audit_receipt_sha256": audit_receipt.get(
            "audit_receipt_sha256"),
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "authority": "none: recomputation proves internal "
                     "consistency only, not authenticity "
                     "or live delivery",
        "plain_summary": (
            "watch delivery hardening audit receipt "
            f"recomputes: valid={not findings}; ack is "
            "not a fix, fixture is not live and no "
            "authority is minted."),
    }

# --- Hardening audit-watch successor (stacked on #196).
# One hardening-audit poll vs caller-owned previous receipt
# hash-verified strict under sealed/hashed thresholds
# (label, finding severities, finding growth).  Closed
# events baseline/no_change/new_finding/finding_resolved/
# finding_growth/fixture_as_live/ack_counted_as_fixed/
# recovered/rung_down.  Receipt-only: sends nothing,
# appends nothing, schedules nothing, mints no authority;
# ack is never fixed, fixture is never live, proof levels
# stay encoded != handed_off != received != acked in the
# audited evidence, and the watch receipt hash is unkeyed
# sha256 consistency, not authenticity.  Verify re-derives
# the events from the bound snapshots + sealed spec.

ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-audit-watch/1")
HARDENING_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "finding_growth",
    "fixture_as_live", "ack_counted_as_fixed",
    "recovered", "rung_down")
MAX_HARDENING_AUDIT_WATCH_LABEL = 80


def _hardening_audit_watch_spec(label, severities,
                                finding_growth):
    """Sealed thresholds; strict, never clamped."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(
            label.strip()) > MAX_HARDENING_AUDIT_WATCH_LABEL:
        raise ValueError(
            "hardening_audit_watch_label must be a string "
            f"of <= {MAX_HARDENING_AUDIT_WATCH_LABEL} chars")
    _refuse_secret_shaped(label, "hardening_audit_watch_label")
    if severities is None or severities == "":
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [p.strip() for p in severities.split(",")
                  if p.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            s not in ALERT_SEVERITIES for s in chosen):
        raise ValueError(
            "hardening_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(ALERT_SEVERITIES)}")
    if finding_growth is None or finding_growth == "":
        growth = 1
    elif isinstance(finding_growth, bool) or not isinstance(
            finding_growth, int) or not (
            1 <= finding_growth <= 100_000):
        raise ValueError(
            "hardening_audit_watch_finding_growth must be "
            "an integer 1..100000, refused, never clamped")
    else:
        growth = finding_growth
    spec = {
        "label": label.strip(),
        "finding_severities": [
            s for s in ALERT_SEVERITIES if s in chosen],
        "finding_growth": growth,
    }
    spec["spec_hash"] = _sha(spec)
    return spec


def _hardening_audit_snapshot(receipt):
    by_code = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code"):
            by_code[row["code"]] = by_code.get(
                row["code"], 0) + 1
    return {
        "audit_receipt_sha256":
            receipt.get("audit_receipt_sha256"),
        "report_receipt_sha256":
            receipt.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "chain_head_sha256":
            receipt.get("chain_head_sha256"),
        "clean": receipt.get("clean"),
        "findings_by_code": by_code,
        "severity_counts": dict(
            receipt.get("severity_counts") or {}),
        "outcome_counts": dict(
            receipt.get("outcome_counts") or {}),
        "outcomes_total": receipt.get("outcomes_total"),
        "receipts_total": receipt.get("receipts_total"),
        "prior_receipts": receipt.get("prior_receipts"),
        "partial_delivery": receipt.get("partial_delivery"),
        "bounds": dict(receipt.get("bounds") or {}),
        "rederived_envelopes":
            receipt.get("rederived_envelopes"),
        "fixture_as_live":
            by_code.get("fixture_as_live", 0) > 0,
        "ack_counted_as_fixed":
            by_code.get("ack_counted_as_fixed", 0) > 0,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
    }


def _validate_hardening_audit_snapshot(snap):
    if not isinstance(snap, dict):
        return None
    by_code = snap.get("findings_by_code")
    counts = snap.get("severity_counts")
    outcomes = snap.get("outcome_counts")
    if not isinstance(by_code, dict) or not isinstance(
            counts, dict) or not isinstance(outcomes, dict):
        return None
    derived = {}
    for code, n in by_code.items():
        if code not in WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS \
                or isinstance(n, bool) or not isinstance(
                    n, int) or not 0 < n <= 100_000:
            return None
        severity = WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS[code]
        derived[severity] = derived.get(severity, 0) + n
    if counts != derived:
        return None
    if snap.get("clean") is not (not by_code):
        return None
    for status, n in outcomes.items():
        if not isinstance(status, str) or isinstance(
                n, bool) or not isinstance(n, int) \
                or not 0 <= n <= 100_000:
            return None
    if snap.get("outcomes_total") != sum(outcomes.values()):
        return None
    for name in ("receipts_total", "prior_receipts"):
        value = snap.get(name)
        if isinstance(value, bool) or not isinstance(
                value, int) or not 0 <= value <= 100_000:
            return None
    if snap["prior_receipts"] > snap["receipts_total"]:
        return None
    if not isinstance(snap.get("partial_delivery"), bool) \
            or not isinstance(
                snap.get("rederived_envelopes"), bool):
        return None
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return None
    if snap.get("ack_counted_as_fixed") is not (
            by_code.get("ack_counted_as_fixed", 0) > 0):
        return None
    if snap.get("ack_is_not_fixed") is not True \
            or snap.get("fixed_claimed") is not False \
            or snap.get("external_send_claimed") is not False:
        return None
    if not isinstance(snap.get("audit_receipt_sha256"), str) \
            or not re.fullmatch(
                r"[0-9a-f]{64}",
                snap["audit_receipt_sha256"]):
        return None
    bounds = snap.get("bounds")
    if not isinstance(bounds, dict) or set(bounds) != {
            "cooldown_s", "max_attempts",
            "retry_backoff_s", "fixture"}:
        return None
    return snap


def _unwrap_hardening_receipt(value, where):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(
                f"{where} must be an object or its JSON"
            ) from None
    if isinstance(value, dict):
        for key in ("hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt",
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_receipt",
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt",
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_receipt",
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt",
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_receipt",
                    "hardening_watch_delivery_audit_"
                    "watch_receipt",
                    "hardening_watch_delivery_"
                    "audit_receipt",
                    "hardening_audit_watch_receipt",
                    "hardening_audit_receipt", "watch_receipt"):
            if isinstance(value.get(key), dict):
                value = value[key]
                break
    return value


def _parse_previous_hardening_audit_watch(previous):
    previous = _unwrap_hardening_receipt(
        previous, "previous_hardening_audit_watch")
    if not isinstance(previous, dict):
        raise ValueError(
            "previous_hardening_audit_watch must be an "
            "object or its JSON")
    _refuse_secret_shaped(
        previous, "previous_hardening_audit_watch")
    fmt = previous.get("format")
    if fmt == ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT:
        core = {k: v for k, v in previous.items()
                if k != "watch_receipt_sha256"}
        if _sha(core) != previous.get(
                "watch_receipt_sha256"):
            raise ValueError(
                "previous_hardening_audit_watch receipt "
                "hash mismatch; tampered state refused, "
                "never compared unverified")
        if previous.get("delivery") != \
                "receipt_only_no_external_send" \
                or previous.get("ack_is_not_fixed") is not True \
                or previous.get("fixed_claimed") is not False \
                or previous.get(
                    "external_send_claimed") is not False:
            raise ValueError(
                "previous_hardening_audit_watch carries a "
                "forged delivery/ack/fixed claim; refused")
        snap = _validate_hardening_audit_snapshot(
            previous.get("snapshot"))
        if snap is None and not previous.get("rung_down"):
            raise ValueError(
                "previous_hardening_audit_watch snapshot "
                "inconsistent; refused")
        spec = previous.get("spec") or {}
        return {"snapshot": snap,
                "previous_hash":
                    previous["watch_receipt_sha256"],
                "spec_hash": spec.get("spec_hash"),
                "rung_down": bool(previous.get("rung_down"))}
    if fmt == ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT:
        verified = verify_alert_delivery_audit_watch_delivery_hardening_audit(
            previous)
        if not verified.get("valid"):
            raise ValueError(
                "previous_hardening_audit_watch hardening-"
                "audit receipt does not recompute "
                f"({', '.join(verified['findings'])}); "
                "refused, never compared unverified")
        snap = _validate_hardening_audit_snapshot(
            _hardening_audit_snapshot(previous))
        if snap is None:
            raise ValueError(
                "previous_hardening_audit_watch audit "
                "snapshot inconsistent; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["audit_receipt_sha256"],
                "spec_hash": None, "rung_down": False}
    raise ValueError(
        "previous_hardening_audit_watch carries no "
        f"{ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT} "
        f"or {ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_FORMAT} "
        "receipt; refused")


def _hardening_audit_watch_events(spec, prev, snap,
                                  rung_reason):
    events = []

    def emit(name, **detail):
        assert name in HARDENING_AUDIT_WATCH_EVENTS, name
        events.append({"event": name, **detail})

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_audit",
             comparison_claimed=False,
             carried_snapshot=prev is not None
             and prev.get("snapshot") is not None)
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"].get(
                 "fixture_as_live", 0),
             note="fixture counted as live in the "
                  "hardening audit; alarms every poll, "
                  "fixture is not live")
    if snap["ack_counted_as_fixed"]:
        emit("ack_counted_as_fixed",
             count=snap["findings_by_code"].get(
                 "ack_counted_as_fixed", 0),
             note="ack counted as fixed in the hardening "
                  "audit; alarms every poll, ack is "
                  "never a fix")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["clean"]:
            emit("recovered",
                 note="previous poll rung-down, hardening "
                      "audit clean again; no baseline "
                      "was carried")
        else:
            emit("baseline", clean=snap["clean"],
                 severity_counts=snap["severity_counts"],
                 outcome_counts=snap["outcome_counts"],
                 partial_delivery=snap["partial_delivery"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return events
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    total_was = sum(before["findings_by_code"].values())
    total_now = sum(snap["findings_by_code"].values())
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now_n = snap["findings_by_code"].get(code, 0)
        if now_n > was:
            row = {"code": code,
                   "severity":
                       WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS[
                           code],
                   "was": was, "now": now_n}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now_n < was:
            resolved_codes.append(
                {"code": code, "was": was, "now": now_n})
    if new_codes:
        emit("new_finding", findings=new_codes,
             below_severity=below)
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes)
    growth = total_now - total_was
    if growth >= spec["finding_growth"]:
        emit("finding_growth", was=total_was, now=total_now,
             growth=growth,
             threshold=spec["finding_growth"],
             note="hardening-audit findings grew at/above "
                  "the sealed threshold; ack is not a fix")
    if prev.get("rung_down") and snap["clean"]:
        emit("recovered",
             note="previous poll rung-down, hardening "
                  "audit clean again")
    if not events:
        emit("no_change", clean=snap["clean"],
             severity_counts=snap["severity_counts"],
             outcome_counts=snap["outcome_counts"],
             partial_delivery=snap["partial_delivery"],
             below_severity_new=below,
             note="no gated change; receipt-only, "
                  "nothing sent")
    return events


def watch_alert_delivery_audit_watch_delivery_hardening_audit(
        audit_receipt=None, report=None,
        audit_watch_receipt=None, policy=None, *,
        previous=None, label=None, severities=None,
        finding_growth=None, prior_receipts=None,
        prior_delivery=None, now=None, clock=None):
    """Watch one hardening-audit poll; receipt-only."""
    spec = _hardening_audit_watch_spec(
        label, severities, finding_growth)
    prev = None
    if previous not in (None, ""):
        prev = _parse_previous_hardening_audit_watch(previous)
    snap = None
    rung_reason = None
    receipt = None
    if audit_receipt not in (None, ""):
        raw = _unwrap_hardening_receipt(
            audit_receipt, "watch_delivery_hardening_audit_receipt")
        try:
            verified = verify_alert_delivery_audit_watch_delivery_hardening_audit(
                raw, report=report,
                audit_watch_receipt=audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            verified = {"valid": False}
        if not verified.get("valid"):
            rung_reason = "current_audit_hash_inconsistent"
        else:
            receipt = raw
    elif report not in (None, ""):
        try:
            audit = audit_alert_delivery_audit_watch_delivery_hardening(
                report,
                audit_watch_receipt=audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
            receipt = audit["hardening_audit_receipt"]
        except ValueError:
            rung_reason = "current_audit_underivable"
    else:
        rung_reason = "no_current_hardening_audit_supplied"
    if receipt is not None:
        snap = _validate_hardening_audit_snapshot(
            _hardening_audit_snapshot(receipt))
        if snap is None:
            rung_reason = "current_audit_snapshot_inconsistent"
    events = _hardening_audit_watch_events(
        spec, prev, snap, rung_reason)
    event_names = [e["event"] for e in events]
    carried = snap
    if carried is None and prev is not None:
        carried = prev.get("snapshot")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    core = {
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch",
        "spec": spec,
        "previous_hash":
            prev["previous_hash"] if prev else None,
        "previous_snapshot":
            prev.get("snapshot") if prev else None,
        "previous_rung_down":
            bool(prev and prev.get("rung_down")),
        "snapshot": carried,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "spec_changed": spec_changed,
        "events": events, "event_names": event_names,
        "delivery": "receipt_only_no_external_send",
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: receipt-only hardening "
                     "audit watch; unkeyed sha256 "
                     "consistency only, not authenticity, "
                     "ack is not a fix and fixture is "
                     "not live",
    }
    receipt_out = {**core,
                   "watch_receipt_sha256": _sha(core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt_out,
            "hardening_audit_watch_receipt": receipt_out,
            "valid": rung_reason is None
            and not (carried or {}).get("fixture_as_live")
            and not (carried or {}).get(
                "ack_counted_as_fixed"),
            "event_vocabulary":
                list(HARDENING_AUDIT_WATCH_EVENTS),
            "plain_summary": (
                "hardening audit watch: "
                + ", ".join(event_names)
                + "; receipt-only, ack is not a fix, "
                  "fixture is not live, watch sends "
                  "nothing."),
            "honesty": "comparison over caller-supplied "
                       "hardening-audit evidence only; "
                       "a clean watch proves internal "
                       "consistency, not that a sender "
                       "told the truth"}


def verify_alert_delivery_audit_watch_delivery_hardening_audit_watch(
        watch_receipt):
    """Re-derive a hardening-audit-watch receipt."""
    receipt = _unwrap_hardening_receipt(
        watch_receipt, "hardening_audit_watch_receipt")
    if not isinstance(receipt, dict) or receipt.get(
            "format") != \
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT:
        raise ValueError(
            "hardening audit watch verify needs a "
            f"{ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT} "
            "receipt; nothing is trusted without it")
    _refuse_secret_shaped(receipt,
                          "hardening audit watch receipt")
    findings = []
    core = {k: v for k, v in receipt.items() if k not in (
        "watch_receipt_sha256", "ok", "organ",
        "hardening_audit_watch_receipt", "valid",
        "event_vocabulary", "plain_summary", "honesty")}
    if _sha(core) != receipt.get("watch_receipt_sha256"):
        findings.append("watch_receipt_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _sha(sealed):
        findings.append("spec_seal_mismatch")
    else:
        try:
            resealed = _hardening_audit_watch_spec(
                spec.get("label"),
                spec.get("finding_severities"),
                spec.get("finding_growth"))
            if resealed != spec:
                findings.append("spec_outside_vocabulary")
        except ValueError:
            findings.append("spec_outside_vocabulary")
    if receipt.get("delivery") != \
            "receipt_only_no_external_send":
        findings.append("delivery_claim_forged")
    if receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    authority = receipt.get("authority")
    if not isinstance(authority, str) or not authority.startswith(
            "none:"):
        findings.append("forged_authority_claim")
    snap = receipt.get("snapshot")
    if snap is not None and \
            _validate_hardening_audit_snapshot(snap) is None:
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and \
            _validate_hardening_audit_snapshot(
                prev_snap) is None:
        findings.append("previous_snapshot_inconsistent")
    if not findings:
        prev = None
        if receipt.get("previous_hash") is not None:
            prev = {"snapshot": prev_snap,
                    "previous_hash":
                        receipt["previous_hash"],
                    "spec_hash": None,
                    "rung_down": bool(
                        receipt.get("previous_rung_down"))}
        current = None if receipt.get("rung_down") else snap
        events = _hardening_audit_watch_events(
            spec, prev, current, receipt.get("rung_reason"))
        if events != receipt.get("events") or [
                e["event"] for e in events] != receipt.get(
                    "event_names"):
            findings.append("events_do_not_rederive")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_verify",
        "format":
            ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_HARDENING_AUDIT_WATCH_FORMAT,
        "valid": not findings, "findings": findings,
        "event_names": receipt.get("event_names"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves internal "
                     "consistency only, not authenticity "
                     "or live delivery",
        "plain_summary": (
            "hardening audit watch receipt re-derives: "
            f"valid={not findings}; ack is not a fix, "
            "fixture is not live and no authority is "
            "minted."),
    }


# --- Hardening audit-watch delivery successor (stacked
# on #204).  Hash-verified hardening-audit-watch events
# encoded for allowlisted channels (masked targets),
# attempted only through an injected sender seam: the
# tool/endpoint surface is plan/encode-only named with
# no sender, strict authorize exactly True (plus
# external_authorized exactly True), dedupe/cooldown
# over caller-owned prior delivery, bounded retry with
# injected-clock backoff and dead-letter, partial
# named, hash-chained receipts, proof encoded !=
# handed_off != received != acked.  Plain words plan
# only; deliver is POST-only, verify is a GET pure
# read.  Fixture is never live, ack is never fixed,
# and the receipt hash is unkeyed sha256 consistency,
# not authenticity.

HARDENING_AUDIT_WATCH_DELIVERY_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-audit-watch-delivery/1")
HARDENING_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-audit-watch-delivery-receipt/1")
_HARDENING_AUDIT_WATCH_EVENT_SEVERITY = {
    "baseline": "low",
    "finding_resolved": "low",
    "recovered": "low",
    "finding_growth": "high",
    "rung_down": "high",
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
}


def _hardening_watch_receipt_of(value: Any) -> dict[str, Any]:
    """Hash-verified hardening watch receipt or refusal."""
    _refuse_secret_shaped(
        value, "hardening_audit_watch_receipt")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(
                "hardening_audit_watch_receipt must be "
                "an object or its JSON") from None
    if isinstance(value, dict) and isinstance(
            value.get("hardening_audit_watch_receipt"),
            dict):
        value = value["hardening_audit_watch_receipt"]
    if not isinstance(value, dict):
        raise ValueError(
            "hardening_audit_watch_receipt must be a "
            "hardening audit watch receipt object")
    verified = (
        verify_alert_delivery_audit_watch_delivery_hardening_audit_watch(
            value))
    if not verified.get("valid"):
        raise ValueError(
            "hardening_audit_watch_receipt does not "
            "re-derive ("
            + ", ".join(verified.get("findings") or [])
            + "); delivery refused, never encoded from "
            "unverified hardening-watch state")
    return value


def _hardening_watch_event_severity(
        event: dict[str, Any]) -> str:
    name = event.get("event")
    if name == "new_finding":
        severities = [row.get("severity") for row in
                      event.get("findings") or []
                      if isinstance(row, dict)]
        for severity in ALERT_SEVERITIES:
            if severity in severities:
                return severity
        return "high"
    return _HARDENING_AUDIT_WATCH_EVENT_SEVERITY[name]


def _render_hardening_watch_delivery(
        kind: str, event: dict, severity: str,
        masked: str) -> Any:
    text = (f"Proof alert delivery hardening audit watch "
            f"{event['event']} ({severity}) to {masked}; "
            "ack is not a fix, fixture is not live")
    if kind == "webhook_digest":
        return {"event": event["event"],
                "severity": severity, "text": text,
                "target_masked": masked,
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True}
    if kind == "email":
        return {"subject": "[proof hardening audit watch] "
                           f"{event['event']} ({severity})",
                "body": text}
    if kind == "incident_queue":
        return text[:160]
    return text


def _verify_hardening_watch_delivery_chain(
        receipts: Any) -> list[dict]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) or len(receipts) > \
            MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "hardening watch delivery receipts must be "
            f"a list of at most "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused, "
            "never truncated into a shorter history")
    _refuse_secret_shaped(
        receipts, "hardening watch delivery receipts")
    prev = "genesis"
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict) or receipt.get(
                "format") != \
                HARDENING_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT \
                or receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or receipt.get("status") not in \
                ALERT_DELIVERY_STATUSES \
                or not _is_hash(receipt.get(
                    "envelope_sha256")):
            raise ValueError(
                "hardening watch delivery chain broken "
                f"at receipt {index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"hardening watch delivery receipt "
                f"{index} hash mismatch; tampered "
                "delivery history is refused")
        proof = receipt.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level \
                or receipt.get("ack_is_not_fixed") \
                is not True:
            raise ValueError(
                "hardening watch delivery receipt "
                f"proof/claim inconsistent at {index}")
        live = receipt.get("status") == \
            "delivered_live" and not receipt.get(
                "fixture")
        if receipt.get("live") is not live:
            raise ValueError(
                "hardening watch delivery live flag "
                "inconsistent; fixture is never live "
                f"at receipt {index}")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def _prior_hardening_watch_receipts(
        prior_receipts: Any,
        prior_delivery: Any) -> list[dict]:
    extracted = None
    if prior_delivery not in (None, ""):
        _refuse_secret_shaped(
            prior_delivery, "hardening_watch_delivery_prior")
        value = prior_delivery
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError(
                    "hardening_watch_delivery_prior must "
                    "be a delivery report, a receipts "
                    "list or their JSON") from None
        if isinstance(value, dict):
            extracted = value.get("receipts")
            if extracted is None and isinstance(
                    value.get("delivery_report"), dict):
                extracted = value["delivery_report"].get(
                    "receipts")
        else:
            extracted = value
        if extracted is None:
            raise ValueError(
                "hardening_watch_delivery_prior report "
                "carries no receipts; dedupe/cooldown "
                "cannot be derived")
    if prior_receipts is not None and extracted is not None \
            and prior_receipts != extracted:
        raise ValueError(
            "prior receipts and prior delivery disagree; "
            "send one caller-owned history, not two")
    return _verify_hardening_watch_delivery_chain(
        extracted if extracted is not None
        else prior_receipts)


def _plan_hardening_watch_delivery(
        hardening_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None, clock: Any = None,
        include_target: bool = False) -> dict[str, Any]:
    receipt = _hardening_watch_receipt_of(
        hardening_audit_watch_receipt)
    _refuse_secret_shaped(policy, "delivery policy")
    parsed = _watch_delivery_policy(policy)
    chain = _prior_hardening_watch_receipts(
        prior_receipts, prior_delivery)
    moment = _watch_delivery_now(clock, now)
    delivered_hashes = {
        r["envelope_sha256"] for r in chain
        if r.get("status") in ("delivered_live",
                               "delivered_fixture")}
    delivered_keys = {
        (r.get("watch_receipt_sha256"), r.get("event"),
         r.get("channel_id"), r.get("target_ref_sha256"))
        for r in chain if r.get("status") in (
            "delivered_live", "delivered_fixture")}
    attempts: dict[str, int] = {}
    last_attempt: dict[str, datetime] = {}
    for row in chain:
        attempts[row["envelope_sha256"]] = attempts.get(
            row["envelope_sha256"], 0) + 1
        if row.get("status") in _WATCH_ATTEMPT_STATUSES:
            key = row.get("cooldown_key") or _cooldown_key(
                row.get("event"), row.get("channel_id"),
                row.get("target_ref_sha256"))
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            if key not in last_attempt or \
                    at > last_attempt[key]:
                last_attempt[key] = at
    min_index = ALERT_SEVERITIES.index(
        parsed["min_severity"])
    envelopes: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for index, event in enumerate(receipt["events"]):
        name = event["event"]
        if name == "no_change":
            decisions.append({
                "event_index": index, "event": name,
                "severity": "low",
                "decision": "quiet_no_change_no_delivery"})
            continue
        severity = _hardening_watch_event_severity(event)
        if ALERT_SEVERITIES.index(severity) > min_index:
            decisions.append({
                "event_index": index, "event": name,
                "severity": severity,
                "decision": "below_min_severity"})
            continue
        channel_ids = [c["channel_id"]
                       for c in parsed["channels"].values()
                       if c["enabled"]
                       and severity in c["severities"]]
        decisions.append({
            "event_index": index, "event": name,
            "severity": severity, "decision": "deliver",
            "channel_ids": channel_ids})
        for channel_id in channel_ids:
            channel = parsed["channels"][channel_id]
            masked = _mask_watch_target(
                channel["kind"], channel["target_ref"])
            rendered = _render_hardening_watch_delivery(
                channel["kind"], event, severity, masked)
            cooldown_key = _cooldown_key(
                name, channel_id,
                channel["target_ref_sha256"])
            envelope_body = {
                "format":
                    HARDENING_AUDIT_WATCH_DELIVERY_FORMAT,
                "watch_receipt_sha256":
                    receipt["watch_receipt_sha256"],
                "event_index": index, "event": name,
                "event_sha256": _sha(event),
                "severity": severity,
                "channel_id": channel_id,
                "channel_kind": channel["kind"],
                "renderer": WATCH_DELIVERY_RENDERERS[
                    channel["kind"]],
                "target_masked": masked,
                "target_ref_sha256":
                    channel["target_ref_sha256"],
                "rendered_sha256": _sha(rendered),
                "dedupe_key": _sha({
                    "watch": receipt["watch_receipt_sha256"],
                    "event": name,
                    "channel_id": channel_id,
                    "target": channel["target_ref_sha256"]}),
                "cooldown_key": cooldown_key,
                "fixture": parsed["fixture"],
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True,
            }
            envelope_sha = _sha(envelope_body)
            duplicate = envelope_sha in delivered_hashes \
                or (receipt["watch_receipt_sha256"], name,
                    channel_id,
                    channel["target_ref_sha256"]) \
                in delivered_keys
            cooled_until = None
            if parsed["cooldown_s"] > 0 and not duplicate:
                last = last_attempt.get(cooldown_key)
                if last is not None and (
                        moment - last).total_seconds() \
                        < parsed["cooldown_s"]:
                    cooled_until = (
                        last + timedelta(
                            seconds=parsed["cooldown_s"])
                    ).isoformat()
            envelope = {
                **envelope_body,
                "envelope_sha256": envelope_sha,
                "rendered": rendered,
                "duplicate_of_delivered": duplicate,
                "suppressed_cooldown":
                    cooled_until is not None,
                "cooldown_until": cooled_until,
                "prior_attempts":
                    attempts.get(envelope_sha, 0),
            }
            if include_target:
                envelope["target_ref"] = channel["target_ref"]
            envelopes.append(envelope)
    if len(envelopes) > MAX_ALERT_ENVELOPES:
        raise ValueError(
            f"{len(envelopes)} envelopes exceeds cap "
            f"{MAX_ALERT_ENVELOPES}; refused, never "
            "truncated into a quieter delivery")
    plan: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan",
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "watch_receipt_sha256":
            receipt["watch_receipt_sha256"],
        "event_names": list(receipt["event_names"]),
        "delivery": "planned_only_no_external_send",
        "channels": [{
            "channel_id": c["channel_id"],
            "kind": c["kind"],
            "renderer": WATCH_DELIVERY_RENDERERS[c["kind"]],
            "target_masked": _mask_watch_target(
                c["kind"], c["target_ref"]),
            "target_ref_sha256": c["target_ref_sha256"],
            "severities": c["severities"],
            "enabled": c["enabled"]}
            for c in parsed["channels"].values()],
        "min_severity": parsed["min_severity"],
        "policy": {
            "cooldown_s": parsed["cooldown_s"],
            "max_attempts": parsed["max_attempts"],
            "retry_backoff_s": parsed["retry_backoff_s"],
            "fixture": parsed["fixture"]},
        "decisions": decisions, "envelopes": envelopes,
        "envelopes_total": len(envelopes),
        "duplicates": sum(
            1 for e in envelopes
            if e["duplicate_of_delivered"]),
        "suppressed_cooldown": sum(
            1 for e in envelopes
            if e["suppressed_cooldown"]),
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else "genesis"),
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "plain_summary": (
            f"{len(envelopes)} hardening audit watch "
            f"delivery envelope(s) planned for events "
            f"{receipt['event_names']}; no_change is "
            "quiet, encoded is not handed_off, received "
            "or acked, ack is never a fix, fixture is "
            "never live, and nothing has been sent."),
        "honesty": "planning sends nothing; delivery "
                   "exists only through an operator-"
                   "injected sender, targets are masked "
                   "outside the sender envelope, fixture "
                   "delivery is never live, and an "
                   "acknowledgement is never a fix",
    }
    plan["plan_receipt_sha256"] = _sha({
        "watch": plan["watch_receipt_sha256"],
        "envelopes": [e["envelope_sha256"]
                      for e in envelopes],
        "decisions": decisions, "policy": plan["policy"],
        "chain_head": plan["chain_head_sha256"]})
    return plan


def plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery(
        hardening_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Plan hardening-watch envelopes; sends nothing."""
    return _plan_hardening_watch_delivery(
        hardening_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock)


def deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch(
        hardening_audit_watch_receipt: Any, policy: Any, *,
        authorized: bool = False,
        external_authorized: bool = False,
        sender: Any = None,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Attempt delivery via the injected sender only.

    Strict-bool authorization gates the sender; no
    sender, a raising sender or an invalid result is a
    named rung-down per envelope, never a claimed send.
    Duplicate and cooldown-suppressed envelopes skip
    the sender.  Failed/nacked/rung-down attempts retry
    up to the policy max_attempts bound with exponential
    nominal backoff from the injected clock (no sleep,
    no scheduler claimed); exhausted failed/nacked
    envelopes dead-letter.  Handed_off and received are
    not acked, only acked acks, and ack is never a fix.
    A fixture policy with a live sender label is refused
    by name.  Every outcome appends a hash-chained
    receipt carrying the masked target only.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    if sender is not None and not callable(sender):
        raise ValueError("sender must be a callable or None")
    plan = _plan_hardening_watch_delivery(
        hardening_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock, include_target=True)
    bounds = plan["policy"]
    chain = _prior_hardening_watch_receipts(
        prior_receipts, prior_delivery)
    receipts = list(chain)
    outcomes: list[dict[str, Any]] = []
    retry_plan: list[dict[str, Any]] = []

    def record(envelope, status, detail, attempt=0, *,
               handed_off=False, received=False,
               acked=False, evidence_label=None,
               provider_ref=None, retry_at=None):
        if len(receipts) >= MAX_ALERT_DELIVERY_RECEIPTS:
            raise ValueError(
                "hardening watch delivery chain would "
                f"exceed cap {MAX_ALERT_DELIVERY_RECEIPTS}; "
                "refused")
        level = ("acked" if acked else
                 "received" if received else
                 "handed_off" if handed_off else "encoded")
        body = {
            "format":
                HARDENING_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT,
            "seq": len(receipts) + 1,
            "envelope_sha256": envelope["envelope_sha256"],
            "dedupe_key": envelope["dedupe_key"],
            "cooldown_key": envelope["cooldown_key"],
            "watch_receipt_sha256":
                envelope["watch_receipt_sha256"],
            "event_index": envelope["event_index"],
            "event": envelope["event"],
            "event_sha256": envelope["event_sha256"],
            "severity": envelope["severity"],
            "channel_id": envelope["channel_id"],
            "channel_kind": envelope["channel_kind"],
            "renderer": envelope["renderer"],
            "target_masked": envelope["target_masked"],
            "target_ref_sha256":
                envelope["target_ref_sha256"],
            "rendered_sha256": envelope["rendered_sha256"],
            "status": status, "detail": detail[:500],
            "attempt": attempt, "retry_at": retry_at,
            "evidence_label": evidence_label,
            "fixture": bool(envelope["fixture"]
                            or evidence_label == "fixture"),
            "live": status == "delivered_live"
                    and not envelope["fixture"],
            "proof": {"encoded": True,
                      "handed_off": handed_off,
                      "received": received, "acked": acked,
                      "level": level},
            "ack_is_not_fixed": True,
            "provider_ref": (str(provider_ref)[:256]
                             if provider_ref else None),
            "attempted_at": _watch_delivery_now(
                clock, now).isoformat(),
            "prev_receipt_sha256": (
                receipts[-1]["receipt_sha256"] if receipts
                else "genesis"),
        }
        receipt = {**body, "receipt_sha256": _sha(body)}
        receipts.append(receipt)
        return receipt

    def finish(envelope, receipt):
        outcomes.append({
            "envelope_sha256": envelope["envelope_sha256"],
            "channel_id": envelope["channel_id"],
            "event": envelope["event"],
            "severity": envelope["severity"],
            "target_masked": envelope["target_masked"],
            "status": receipt["status"],
            "detail": receipt["detail"],
            "attempts": receipt["attempt"],
            "proof_level": receipt["proof"]["level"],
            "evidence_label": receipt["evidence_label"],
            "live": receipt["live"],
            "fixture": receipt["fixture"],
            "receipt_sha256": receipt["receipt_sha256"]})

    for envelope in plan["envelopes"]:
        if envelope["duplicate_of_delivered"]:
            finish(envelope, record(
                envelope, "duplicate_skipped",
                "envelope already delivered in the prior "
                "delivery; sender not called again"))
            continue
        if envelope["suppressed_cooldown"]:
            finish(envelope, record(
                envelope, "suppressed_cooldown",
                "cooldown: prior attempt inside "
                f"{bounds['cooldown_s']}s cooldown until "
                f"{envelope['cooldown_until']}; sender "
                "not called"))
            continue
        if authorized is not True:
            finish(envelope, record(
                envelope, "blocked_unauthorized",
                "delivery requires authorized to be "
                "exactly True; sender not called"))
            continue
        if external_authorized is not True:
            finish(envelope, record(
                envelope,
                "blocked_external_authorization_required",
                "external delivery requires "
                "external_authorized to be exactly True; "
                "sender not called"))
            continue
        if sender is None:
            finish(envelope, record(
                envelope, "rung_down_no_sender_injected",
                "no sender injected: delivery rung is "
                "down, nothing was sent and nothing is "
                "claimed sent"))
            continue
        final = None
        for attempt in range(1, bounds["max_attempts"] + 1):
            sender_envelope = {
                k: v for k, v in envelope.items()
                if k not in ("duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
            sender_envelope["attempt"] = attempt
            try:
                result = sender(sender_envelope)
            except Exception as exc:
                status = "rung_down_sender_exception"
                detail = (f"sender raised "
                          f"{type(exc).__name__}; nothing "
                          "is claimed sent")
                label = ("fixture" if bounds["fixture"]
                         else None)
                handed = received = acked = False
                provider_ref = None
            else:
                valid = isinstance(result, dict) \
                    and result.get("status") in (
                        "delivered", "handed_off",
                        "received", "acked", "nacked",
                        "failed") \
                    and result.get("evidence_label") in (
                        "live", "fixture")
                provider_ref = (result.get("provider_ref")
                                if valid else None)
                if valid and provider_ref is not None and (
                        not isinstance(provider_ref, str)
                        or len(provider_ref) > 256):
                    valid = False
                    provider_ref = None
                if valid:
                    try:
                        _refuse_secret_shaped(
                            provider_ref, "provider_ref")
                    except ValueError:
                        valid = False
                        provider_ref = None
                if not valid:
                    status = "rung_down_sender_result_invalid"
                    detail = (
                        "sender result must name status "
                        "delivered|handed_off|received|"
                        "acked|nacked|failed and "
                        "evidence_label live|fixture; "
                        "nothing is claimed sent")
                    label = ("fixture" if bounds["fixture"]
                             else None)
                    handed = received = acked = False
                elif bounds["fixture"] and result[
                        "evidence_label"] == "live":
                    status = "failed"
                    detail = ("fixture_as_live_refused: "
                              "fixture delivery is never "
                              "live; nothing is claimed "
                              "delivered live")
                    label = "fixture"
                    handed = received = acked = False
                    provider_ref = None
                else:
                    label = result["evidence_label"]
                    raw_detail = str(
                        result.get("detail") or "")
                    try:
                        _refuse_secret_shaped(
                            raw_detail, "sender detail")
                    except ValueError:
                        raw_detail = (
                            "detail withheld: secret-shaped")
                    sender_status = result["status"]
                    handed = sender_status in (
                        "handed_off", "received", "acked",
                        "delivered", "nacked")
                    received = sender_status in (
                        "received", "acked", "delivered",
                        "nacked")
                    acked = sender_status == "acked"
                    if sender_status in ("delivered",
                                         "acked"):
                        status = (
                            "delivered_live"
                            if label == "live"
                            else "delivered_fixture")
                    else:
                        status = sender_status
                    detail = raw_detail or (
                        f"sender reported {sender_status}")
                    if label == "fixture" and status == \
                            "delivered_fixture":
                        detail += ("; fixture delivery is "
                                   "not live delivery")
                    if acked:
                        detail += "; ack is not a fix"
            retryable = status in (
                "failed", "nacked",
                "rung_down_sender_exception",
                "rung_down_sender_result_invalid")
            retry_at = None
            if retryable and attempt < bounds["max_attempts"]:
                backoff = bounds["retry_backoff_s"] * (
                    2 ** (attempt - 1))
                retry_at = (_watch_delivery_now(clock, now)
                            + timedelta(seconds=backoff)
                            ).isoformat()
                retry_plan.append({
                    "envelope_sha256":
                        envelope["envelope_sha256"],
                    "channel_id": envelope["channel_id"],
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "backoff_s": backoff,
                    "retry_at": retry_at})
            final = record(
                envelope, status, detail, attempt,
                handed_off=handed, received=received,
                acked=acked, evidence_label=label,
                provider_ref=provider_ref,
                retry_at=retry_at)
            if not retryable:
                break
            if attempt == bounds["max_attempts"] \
                    and bounds["max_attempts"] > 1 \
                    and status in ("failed", "nacked"):
                final = record(
                    envelope, "dead_letter",
                    "bounded attempts exhausted "
                    f"({bounds['max_attempts']}); "
                    "dead-lettered, ack is not fixed and "
                    "nothing is claimed delivered",
                    attempt, handed_off=handed,
                    received=received,
                    evidence_label=label)
        finish(envelope, final)
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
    delivered_live = counts.get("delivered_live", 0)
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    public_envelopes = [{
        k: v for k, v in envelope.items()
        if k != "target_ref"}
        for envelope in plan["envelopes"]]
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_deliver",
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": _watch_delivery_now(
            clock, now).isoformat(),
        "watch_receipt_sha256":
            plan["watch_receipt_sha256"],
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "event_names": plan["event_names"],
        "decisions": plan["decisions"],
        "envelopes": public_envelopes,
        "envelopes_total": len(public_envelopes),
        "authorized": authorized,
        "external_authorized": external_authorized,
        "sender_injected": sender is not None,
        "policy": bounds,
        "delivery": (
            "delivered_live_via_injected_sender"
            if delivered_live else
            "no_live_delivery_claimed"),
        "live_deliveries": delivered_live,
        "fixture_deliveries": counts.get(
            "delivered_fixture", 0),
        "partial_delivery": partial,
        "retry_plan": retry_plan,
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "outcome_counts": counts, "outcomes": outcomes,
        "receipts": receipts, "prior_receipts": len(chain),
        "chain_head_sha256": (
            receipts[-1]["receipt_sha256"] if receipts
            else "genesis"),
        "authority": "none: unkeyed hash receipts over "
                     "sender-reported outcomes, not a "
                     "signature and not live-delivery "
                     "proof beyond the sender label",
        "plain_summary": (
            f"hardening audit watch delivery: "
            f"{counts or 'no envelopes'} for events "
            f"{plan['event_names']}"
            f"{' partial' if partial else ''}; encoded "
            "is not handed_off, received or acked, ack "
            "is never a fix, fixture is never live."),
        "honesty": "the organ sends nothing itself; live "
                   "delivery is claimed only for a sender "
                   "result labelled live on a non-fixture "
                   "policy, fixture delivery stays "
                   "fixture, blocked/suppressed/rung-down "
                   "envelopes were not sent, and retry "
                   "times are nominal (no sleep, no "
                   "scheduler)",
    }
    report["report_receipt_sha256"] = _sha({
        "plan": report["plan_receipt_sha256"],
        "outcomes": outcomes, "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": report["chain_head_sha256"]})
    return report


def verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery(
        report: Any,
        hardening_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch delivery report.

    Forged fixed/external/scheduler/persistence claims,
    ack-as-fixed, fixture-as-live, broken chains, wrong
    counts/partial/proof and envelopes that do not
    re-derive from watch receipt + policy are refused
    by name (ValueError), never rounded to valid.
    """
    _refuse_secret_shaped(
        report, "hardening_watch_delivery_report")
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_report must "
                "be an object or its JSON") from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_report must be a "
            f"{HARDENING_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; nothing is trusted without it")
    for claim in ("fixed_claimed", "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim) is not False:
            raise ValueError(
                f"forged authority claim {claim}; "
                "delivery mints no such authority")
    if report.get("ack_is_not_fixed") is not True:
        raise ValueError(
            "ack_counted_as_fixed: ack is never a fix")
    authority = report.get("authority")
    if not isinstance(authority, str) or not \
            authority.startswith("none:"):
        raise ValueError("forged authority claim")
    chain = _verify_hardening_watch_delivery_chain(
        report.get("receipts"))
    if chain and report.get("chain_head_sha256") != \
            chain[-1]["receipt_sha256"]:
        raise ValueError("chain_head_mismatch")
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        raise ValueError("outcomes_not_a_list")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            raise ValueError(
                "outcome status outside vocabulary")
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("fixture") and outcome.get("live"):
            raise ValueError(
                "fixture_as_live: fixture is never live")
    if report.get("outcome_counts") != counts:
        raise ValueError("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        raise ValueError("partial_delivery_mismatch")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        raise ValueError("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        raise ValueError("fixture_deliveries_mismatch")
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        raise ValueError("envelopes_not_a_list")
    if report.get("envelopes_total") != len(envelopes):
        raise ValueError("envelopes_total_mismatch")
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            raise ValueError("envelope_not_an_object")
        if "target_ref" in envelope:
            raise ValueError(
                "raw_target_in_report: targets stay "
                "masked outside the sender envelope")
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            raise ValueError("envelope_hash_mismatch")
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            raise ValueError("channel_outside_allowlist")
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) or \
                "***" not in masked:
            raise ValueError("masked_target_missing")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        raise ValueError("report_receipt_hash_mismatch")
    rederived = False
    if hardening_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            raise ValueError(
                "re-derive needs both the hardening "
                "audit watch receipt and the policy")
        plan = _plan_hardening_watch_delivery(
            hardening_audit_watch_receipt, policy,
            prior_receipts=prior_receipts,
            prior_delivery=prior_delivery, now=now,
            clock=clock)
        if [e["envelope_sha256"] for e in
                plan["envelopes"]] != [
                e.get("envelope_sha256")
                for e in envelopes]:
            raise ValueError("envelopes_do_not_rederive")
        if report.get("watch_receipt_sha256") != \
                plan["watch_receipt_sha256"]:
            raise ValueError("watch_receipt_hash_mismatch")
        rederived = True
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_verify",
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_FORMAT,
        "valid": True, "findings": [],
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery report "
            "re-derives; ack is not a fix, fixture is "
            "not live and no authority is minted."),
    }


HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-audit-watch-delivery-audit/1")
HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS = {
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
    "no_change_delivered": "critical",
    "raw_target_in_report": "critical",
    "masked_target_raw_echo": "critical",
    "secret_or_path_present": "critical",
    "forged_authority_claim": "critical",
    "receipt_chain_broken": "critical",
    "duplicate_resent": "critical",
    "report_hash_mismatch": "high",
    "chain_head_mismatch": "high",
    "envelope_hash_mismatch": "high",
    "channel_outside_allowlist": "high",
    "renderer_mismatch": "high",
    "masked_target_mismatch": "high",
    "envelopes_do_not_rederive": "high",
    "rederive_inputs_refused": "high",
    "watch_hash_mismatch": "high",
    "missing_planned_receipt": "high",
    "missing_final_receipt": "high",
    "outcome_without_envelope": "high",
    "receipt_without_envelope": "high",
    "outcome_counts_mismatch": "high",
    "partial_delivery_mismatch": "high",
    "live_deliveries_mismatch": "high",
    "fixture_deliveries_mismatch": "high",
    "retry_bound_exceeded": "high",
    "dead_letter_missing": "high",
    "proof_level_inconsistent": "high",
    "bounds_outside_vocabulary": "high",
    "cooldown_violation": "high",
    "cooldown_suppression_unjustified": "high",
    "attempt_sequence_inconsistent": "medium",
    "suppressed_without_reason": "medium",
    "incomplete_delivery": "medium",
    "partial_delivery": "medium",
    "envelopes_total_mismatch": "medium",
}
_HARDENING_DELIVERY_AUDIT_DELIVERED = frozenset({
    "delivered_live", "delivered_fixture", "handed_off",
    "received"})


def _hardening_delivery_audit_finding(
        findings: list, code: str, *,
        envelope: Any = None,
        channel: Any = None) -> None:
    findings.append({
        "code": code,
        "severity":
            HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS[code],
        "envelope_sha256": envelope if isinstance(
            envelope, str) and re.fullmatch(
                r"[0-9a-f]{64}", envelope) else None,
        "channel_id": channel if isinstance(
            channel, str) and re.fullmatch(
                r"[A-Za-z0-9_.\-]{1,64}", channel)
            else None})


def audit_hardening_audit_watch_delivery(
        report: Any,
        hardening_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Audit a hardening-watch delivery report read-only.

    Distinct from the parallel delivery-audit chain: this
    audits only the hardening audit-watch delivery report
    of the stacked successor.  Hash recomputation (report,
    envelope, rendered, chain head), completeness (every
    envelope carries a planned/first receipt and a final
    receipt matching its outcome; no outcome or new
    receipt without an envelope), dedupe (a delivered
    envelope never re-sent) and cooldown (no sender
    attempt inside the sealed window, suppression only
    when justified) are re-derived.  Fixture-as-live,
    ack-as-fixed and a delivered no_change are critical.
    Findings are a closed vocabulary; secret-shaped
    evidence is a finding by code only, never echoed.
    The audit sends nothing and its receipt is an
    unkeyed consistency hash, not authenticity.
    """
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening watch delivery audit needs a "
                "delivery report object or its JSON"
            ) from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening watch delivery audit needs a "
            f"{HARDENING_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; no report is invented")
    findings: list[dict[str, Any]] = []

    def find(code, **kw):
        _hardening_delivery_audit_finding(
            findings, code, **kw)

    try:
        _refuse_secret_shaped(
            report, "hardening watch delivery report")
    except ValueError:
        find("secret_or_path_present")
    if _hardening_raw_target_present(report):
        find("raw_target_in_report")
    for claim in ("signed", "authenticated", "signature",
                  "authority_granted", "fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim):
            find("forged_authority_claim")
    if report.get("ack_is_not_fixed") is not True:
        find("ack_counted_as_fixed")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        find("forged_authority_claim")
    bounds = report.get("policy") \
        if isinstance(report.get("policy"), dict) else {}
    cooldown_s = bounds.get("cooldown_s", 0)
    max_attempts = bounds.get("max_attempts", 1)
    backoff_s = bounds.get("retry_backoff_s", 60)
    fixture_policy = bounds.get("fixture", False)
    bounds_ok = (
        isinstance(cooldown_s, int)
        and not isinstance(cooldown_s, bool)
        and 0 <= cooldown_s <= MAX_WATCH_DELIVERY_COOLDOWN_S
        and isinstance(max_attempts, int)
        and not isinstance(max_attempts, bool)
        and 1 <= max_attempts <= MAX_WATCH_DELIVERY_ATTEMPTS
        and isinstance(backoff_s, int)
        and not isinstance(backoff_s, bool)
        and 0 <= backoff_s <= MAX_WATCH_DELIVERY_BACKOFF_S
        and isinstance(fixture_policy, bool))
    if not bounds_ok:
        find("bounds_outside_vocabulary")
        cooldown_s = cooldown_s if isinstance(
            cooldown_s, int) and not isinstance(
                cooldown_s, bool) and 0 <= cooldown_s \
            <= MAX_WATCH_DELIVERY_COOLDOWN_S else 0
        max_attempts = max_attempts if isinstance(
            max_attempts, int) and not isinstance(
                max_attempts, bool) and 1 <= max_attempts \
            <= MAX_WATCH_DELIVERY_ATTEMPTS \
            else MAX_WATCH_DELIVERY_ATTEMPTS
        fixture_policy = fixture_policy is True
    try:
        chain = _verify_hardening_watch_delivery_chain(
            report.get("receipts"))
    except ValueError:
        chain = [row for row in (
            report.get("receipts") or [])
            if isinstance(row, dict)] \
            if isinstance(report.get("receipts"), list) \
            else []
        find("receipt_chain_broken")
    if (chain and report.get("chain_head_sha256") !=
            chain[-1].get("receipt_sha256")) or (
            not chain and report.get(
                "chain_head_sha256") not in (None, "genesis")):
        find("chain_head_mismatch")
    prior_count = report.get("prior_receipts")
    if not isinstance(prior_count, int) \
            or isinstance(prior_count, bool) \
            or not 0 <= prior_count <= len(chain):
        prior_count = 0
        if chain:
            find("receipt_without_envelope")
    new_receipts = chain[prior_count:]
    prior_receipts_rows = chain[:prior_count]
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        envelopes = []
        find("envelopes_total_mismatch")
    if report.get("envelopes_total") != len(envelopes):
        find("envelopes_total_mismatch")
    envelope_hashes: list[Any] = []
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            find("envelope_hash_mismatch")
            continue
        envelope_hashes.append(
            envelope.get("envelope_sha256"))
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            find("envelope_hash_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            find("channel_outside_allowlist",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif envelope.get("renderer") != \
                WATCH_DELIVERY_RENDERERS[
                    envelope["channel_kind"]]:
            find("renderer_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) \
                or "***" not in masked:
            find("masked_target_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif _HARDENING_EMAIL_RE.search(masked) or \
                _HARDENING_EMAIL_RE.search(
                    json.dumps(
                        envelope.get("rendered"),
                        default=str)):
            find("masked_target_raw_echo",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("fixture") and \
                envelope.get("live"):
            find("fixture_as_live",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        outcomes = []
        find("outcome_counts_mismatch")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            find("outcome_counts_mismatch")
            continue
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("envelope_sha256") not in \
                envelope_hashes:
            find("outcome_without_envelope",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("event") == "no_change" and \
                outcome.get("status") in \
                _HARDENING_DELIVERY_AUDIT_DELIVERED:
            find("no_change_delivered",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("fixture") and outcome.get("live"):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("status") == "delivered_live" \
                and (outcome.get("fixture")
                     or fixture_policy):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
    if report.get("outcome_counts") != counts:
        find("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in
                    _HARDENING_DELIVERY_AUDIT_DELIVERED)
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        find("partial_delivery_mismatch")
    elif partial:
        find("partial_delivery")
    if outcomes and not delivered and any(
            o.get("status") in (
                "failed", "nacked", "dead_letter")
            for o in outcomes if isinstance(o, dict)):
        find("incomplete_delivery")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        find("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        find("fixture_deliveries_mismatch")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        find("report_hash_mismatch")
    # Completeness + dedupe/cooldown/retry over receipts.
    by_envelope: dict[Any, list[dict]] = {}
    for row in new_receipts:
        by_envelope.setdefault(
            row.get("envelope_sha256"), []).append(row)
        if row.get("envelope_sha256") not in \
                envelope_hashes:
            find("receipt_without_envelope",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("fixture") and row.get("live"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("status") == "delivered_live" \
                and row.get("fixture"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        proof = row.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level:
            find("proof_level_inconsistent",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
    prior_delivered = {
        row.get("envelope_sha256")
        for row in prior_receipts_rows
        if row.get("status") in (
            "delivered_live", "delivered_fixture")}
    outcome_by_envelope = {
        o.get("envelope_sha256"): o for o in outcomes
        if isinstance(o, dict)}
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            continue
        sha = envelope.get("envelope_sha256")
        rows = by_envelope.get(sha) or []
        if not rows:
            find("missing_planned_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            continue
        outcome = outcome_by_envelope.get(sha)
        if outcome is None or rows[-1].get(
                "receipt_sha256") != outcome.get(
                    "receipt_sha256") or rows[-1].get(
                        "status") != outcome.get("status"):
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        attempts = [row.get("attempt") for row in rows
                    if isinstance(row.get("attempt"), int)
                    and not isinstance(
                        row.get("attempt"), bool)
                    and row.get("attempt", 0) > 0]
        if attempts and max(attempts) > max_attempts:
            find("retry_bound_exceeded",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if attempts != sorted(attempts) or (
                attempts and attempts[0] != 1):
            find("attempt_sequence_inconsistent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        final_status = rows[-1].get("status")
        if final_status in ("failed", "nacked") \
                and max_attempts > 1 and attempts \
                and max(attempts) >= max_attempts:
            find("dead_letter_missing",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if sha in prior_delivered and any(
                row.get("status") in
                _WATCH_ATTEMPT_STATUSES for row in rows):
            find("duplicate_resent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if final_status == "suppressed_cooldown":
            if not envelope.get("suppressed_cooldown") \
                    or not envelope.get("cooldown_until"):
                find("cooldown_suppression_unjustified",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
            if not str(rows[-1].get("detail") or ""):
                find("suppressed_without_reason",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
    if cooldown_s > 0:
        last_attempt: dict[Any, tuple] = {}
        for row in chain:
            if row.get("status") not in \
                    _WATCH_ATTEMPT_STATUSES:
                continue
            key = row.get("cooldown_key")
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            previous = last_attempt.get(key)
            if previous is not None and \
                    previous[1] != row.get(
                        "envelope_sha256") and \
                    0 <= (at - previous[0]
                          ).total_seconds() < cooldown_s \
                    and row in new_receipts:
                find("cooldown_violation",
                     envelope=row.get("envelope_sha256"),
                     channel=row.get("channel_id"))
            last_attempt[key] = (
                at, row.get("envelope_sha256"))
    rederived = False
    if hardening_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            find("rederive_inputs_refused")
        else:
            try:
                plan = _plan_hardening_watch_delivery(
                    hardening_audit_watch_receipt, policy,
                    prior_receipts=prior_receipts,
                    prior_delivery=prior_delivery,
                    now=now, clock=clock)
                if [e["envelope_sha256"] for e in
                        plan["envelopes"]] != \
                        envelope_hashes:
                    find("envelopes_do_not_rederive")
                if report.get("watch_receipt_sha256") != \
                        plan["watch_receipt_sha256"]:
                    find("watch_hash_mismatch")
                rederived = True
            except ValueError:
                find("rederive_inputs_refused")
    severity_counts: dict[str, int] = {}
    for finding in findings:
        severity_counts[finding["severity"]] = \
            severity_counts.get(finding["severity"], 0) + 1
    audit_core = {
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit",
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            report.get("watch_receipt_sha256"),
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "envelopes_total": len(envelopes),
        "outcomes_total": len(outcomes),
        "receipts_total": len(chain),
        "prior_receipts": prior_count,
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "findings": findings,
        "severity_counts": severity_counts,
        "clean": not findings,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: unkeyed hash audit receipt "
                     "over recomputation, consistency "
                     "only, not authenticity",
        "plain_summary": (
            "hardening audit watch delivery audit: "
            f"{len(findings)} finding(s) "
            f"{severity_counts or 'clean'}; encoded is "
            "not handed_off, received or acked, ack is "
            "never a fix, fixture is never live, "
            "no_change stays quiet and the audit "
            "sends nothing."),
    }
    receipt = {**audit_core,
               "audit_receipt_sha256": _sha(audit_core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt,
            "hardening_watch_delivery_audit_receipt":
                receipt}


def verify_hardening_audit_watch_delivery_audit(
        audit_receipt: Any, report: Any = None,
        hardening_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch delivery audit receipt.

    Forged authority/ack/fixture claims, findings outside
    the closed vocabulary or with forged severity, and
    counts that do not recompute are findings, never
    rounded to valid.  With the report, the audit is
    re-run and its findings must match exactly.
    """
    if isinstance(audit_receipt, str):
        try:
            audit_receipt = json.loads(audit_receipt)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_receipt "
                "must be an object or its JSON") from None
    if isinstance(audit_receipt, dict) and isinstance(
            audit_receipt.get(
                "hardening_watch_delivery_audit_receipt"),
            dict):
        audit_receipt = audit_receipt[
            "hardening_watch_delivery_audit_receipt"]
    if not isinstance(audit_receipt, dict) \
            or audit_receipt.get("format") != \
            HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_receipt "
            "must be a "
            f"{HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
            "receipt; nothing is trusted without it")
    try:
        _refuse_secret_shaped(
            audit_receipt,
            "hardening_watch_delivery_audit_receipt")
    except ValueError:
        raise ValueError(
            "hardening_watch_delivery_audit_receipt "
            "carries secret-shaped evidence; verify "
            "refuses and never echoes it") from None
    findings: list[str] = []
    core = {k: v for k, v in audit_receipt.items()
            if k not in ("audit_receipt_sha256", "ok",
                         "organ",
                         "hardening_watch_delivery_"
                         "audit_receipt")}
    if _sha(core) != audit_receipt.get(
            "audit_receipt_sha256"):
        findings.append("audit_hash_mismatch")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if audit_receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    if audit_receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    authority = audit_receipt.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        findings.append("forged_authority_claim")
    rows = audit_receipt.get("findings")
    if not isinstance(rows, list):
        findings.append("findings_not_a_list")
        rows = []
    severity_counts: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS:
            findings.append("finding_outside_vocabulary")
            continue
        if row.get("severity") != \
                HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS[
                    row["code"]]:
            findings.append("finding_severity_forged")
        severity_counts[row["severity"]] = \
            severity_counts.get(row["severity"], 0) + 1
    if audit_receipt.get("severity_counts") != \
            severity_counts:
        findings.append("severity_counts_mismatch")
    if audit_receipt.get("clean") is not (not rows):
        findings.append("clean_claim_mismatch")
    if report not in (None, ""):
        try:
            reaudit = audit_hardening_audit_watch_delivery(
                report, hardening_audit_watch_receipt,
                policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            findings.append("reaudit_refused")
        else:
            if reaudit["findings"] != rows or reaudit[
                    "report_receipt_sha256"] != \
                    audit_receipt.get(
                        "report_receipt_sha256"):
                findings.append(
                    "reaudit_findings_mismatch")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_verify",
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "valid": not findings, "findings": findings,
        "audit_findings": rows,
        "severity_counts": severity_counts,
        "clean": audit_receipt.get("clean"),
        "audit_receipt_sha256":
            audit_receipt.get("audit_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit "
            "receipt recomputed; ack is not a fix, "
            "fixture is not live and no authority "
            "is minted."),
    }

# --- Hardening audit-watch delivery audit-watch successor
# (stacked on #233).  One hardening-watch delivery-audit
# poll compared with caller-owned previous state under
# sealed thresholds: previous receipt hash-verified
# strict (tampered state refused, never compared
# unverified), closed events baseline/no_change/
# new_finding/finding_resolved/finding_growth/
# fixture_as_live/ack_counted_as_fixed/recovered/
# rung_down with fixture/ack alarms every poll, verify
# re-derives events from the sealed spec and snapshots.
# Receipt-only: plain words and endpoint GET are pure
# reads, plan/deliver stay POST-only, the watch sends
# nothing, ack is never fixed, fixture is never live,
# and the receipt hash is unkeyed sha256 consistency,
# not authenticity.

HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "finding_growth",
    "fixture_as_live", "ack_counted_as_fixed",
    "recovered", "rung_down")
MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_LABEL = 80


def _hardening_watch_delivery_audit_watch_spec(label, severities,
                                finding_growth):
    """Sealed thresholds; strict, never clamped."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(
            label.strip()) > MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_LABEL:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_label must be a string "
            f"of <= {MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_LABEL} chars")
    _refuse_secret_shaped(label, "hardening_watch_delivery_audit_watch_label")
    if severities is None or severities == "":
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [p.strip() for p in severities.split(",")
                  if p.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            s not in ALERT_SEVERITIES for s in chosen):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(ALERT_SEVERITIES)}")
    if finding_growth is None or finding_growth == "":
        growth = 1
    elif isinstance(finding_growth, bool) or not isinstance(
            finding_growth, int) or not (
            1 <= finding_growth <= 100_000):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_finding_growth must be "
            "an integer 1..100000, refused, never clamped")
    else:
        growth = finding_growth
    spec = {
        "label": label.strip(),
        "finding_severities": [
            s for s in ALERT_SEVERITIES if s in chosen],
        "finding_growth": growth,
    }
    spec["spec_hash"] = _sha(spec)
    return spec


def _hardening_watch_delivery_audit_snapshot(receipt):
    by_code = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code"):
            by_code[row["code"]] = by_code.get(
                row["code"], 0) + 1
    return {
        "audit_receipt_sha256":
            receipt.get("audit_receipt_sha256"),
        "report_receipt_sha256":
            receipt.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "chain_head_sha256":
            receipt.get("chain_head_sha256"),
        "clean": receipt.get("clean"),
        "findings_by_code": by_code,
        "severity_counts": dict(
            receipt.get("severity_counts") or {}),
        "outcome_counts": dict(
            receipt.get("outcome_counts") or {}),
        "outcomes_total": receipt.get("outcomes_total"),
        "receipts_total": receipt.get("receipts_total"),
        "prior_receipts": receipt.get("prior_receipts"),
        "partial_delivery": receipt.get("partial_delivery"),
        "envelopes_total": receipt.get("envelopes_total"),
        "rederived_envelopes":
            receipt.get("rederived_envelopes"),
        "fixture_as_live":
            by_code.get("fixture_as_live", 0) > 0,
        "ack_counted_as_fixed":
            by_code.get("ack_counted_as_fixed", 0) > 0,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
    }


def _validate_hardening_watch_delivery_audit_snapshot(snap):
    if not isinstance(snap, dict):
        return None
    by_code = snap.get("findings_by_code")
    counts = snap.get("severity_counts")
    outcomes = snap.get("outcome_counts")
    if not isinstance(by_code, dict) or not isinstance(
            counts, dict) or not isinstance(outcomes, dict):
        return None
    derived = {}
    for code, n in by_code.items():
        if code not in HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS \
                or isinstance(n, bool) or not isinstance(
                    n, int) or not 0 < n <= 100_000:
            return None
        severity = HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS[code]
        derived[severity] = derived.get(severity, 0) + n
    if counts != derived:
        return None
    if snap.get("clean") is not (not by_code):
        return None
    for status, n in outcomes.items():
        if not isinstance(status, str) or isinstance(
                n, bool) or not isinstance(n, int) \
                or not 0 <= n <= 100_000:
            return None
    if snap.get("outcomes_total") != sum(outcomes.values()):
        return None
    for name in ("receipts_total", "prior_receipts"):
        value = snap.get(name)
        if isinstance(value, bool) or not isinstance(
                value, int) or not 0 <= value <= 100_000:
            return None
    if snap["prior_receipts"] > snap["receipts_total"]:
        return None
    if not isinstance(snap.get("partial_delivery"), bool) \
            or not isinstance(
                snap.get("rederived_envelopes"), bool):
        return None
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return None
    if snap.get("ack_counted_as_fixed") is not (
            by_code.get("ack_counted_as_fixed", 0) > 0):
        return None
    if snap.get("ack_is_not_fixed") is not True \
            or snap.get("fixed_claimed") is not False \
            or snap.get("external_send_claimed") is not False:
        return None
    if not isinstance(snap.get("audit_receipt_sha256"), str) \
            or not re.fullmatch(
                r"[0-9a-f]{64}",
                snap["audit_receipt_sha256"]):
        return None
    if isinstance(snap.get("envelopes_total"), bool) \
            or not isinstance(
                snap.get("envelopes_total"), int) \
            or not 0 <= snap["envelopes_total"] <= 100_000:
        return None
    for name in ("report_receipt_sha256",
                 "watch_receipt_sha256",
                 "chain_head_sha256"):
        value = snap.get(name)
        if value is not None and not (
                isinstance(value, str) and re.fullmatch(
                    r"[0-9a-f]{64}", value)):
            return None
    return snap



def _parse_previous_hardening_watch_delivery_audit_watch(previous):
    previous = _unwrap_hardening_receipt(
        previous, "previous_hardening_watch_delivery_audit_watch")
    if not isinstance(previous, dict):
        raise ValueError(
            "previous_hardening_watch_delivery_audit_watch must be an "
            "object or its JSON")
    _refuse_secret_shaped(
        previous, "previous_hardening_watch_delivery_audit_watch")
    fmt = previous.get("format")
    if fmt == HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        core = {k: v for k, v in previous.items()
                if k != "watch_receipt_sha256"}
        if _sha(core) != previous.get(
                "watch_receipt_sha256"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch receipt "
                "hash mismatch; tampered state refused, "
                "never compared unverified")
        if previous.get("delivery") != \
                "receipt_only_no_external_send" \
                or previous.get("ack_is_not_fixed") is not True \
                or previous.get("fixed_claimed") is not False \
                or previous.get(
                    "external_send_claimed") is not False:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch carries a "
                "forged delivery/ack/fixed claim; refused")
        snap = _validate_hardening_watch_delivery_audit_snapshot(
            previous.get("snapshot"))
        if snap is None and not previous.get("rung_down"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch snapshot "
                "inconsistent; refused")
        spec = previous.get("spec") or {}
        return {"snapshot": snap,
                "previous_hash":
                    previous["watch_receipt_sha256"],
                "spec_hash": spec.get("spec_hash"),
                "rung_down": bool(previous.get("rung_down"))}
    if fmt == HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        verified = verify_hardening_audit_watch_delivery_audit(
            previous)
        if not verified.get("valid"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch hardening-"
                "audit receipt does not recompute "
                f"({', '.join(verified['findings'])}); "
                "refused, never compared unverified")
        snap = _validate_hardening_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_snapshot(previous))
        if snap is None:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch audit "
                "snapshot inconsistent; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["audit_receipt_sha256"],
                "spec_hash": None, "rung_down": False}
    raise ValueError(
        "previous_hardening_watch_delivery_audit_watch carries no "
        f"{HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
        f"or {HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
        "receipt; refused")


def _hardening_watch_delivery_audit_watch_events(spec, prev, snap,
                                  rung_reason):
    events = []

    def emit(name, **detail):
        assert name in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({"event": name, **detail})

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_delivery_audit",
             comparison_claimed=False,
             carried_snapshot=prev is not None
             and prev.get("snapshot") is not None)
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"].get(
                 "fixture_as_live", 0),
             note="fixture counted as live in the "
                  "hardening watch delivery audit; alarms every poll, "
                  "fixture is not live")
    if snap["ack_counted_as_fixed"]:
        emit("ack_counted_as_fixed",
             count=snap["findings_by_code"].get(
                 "ack_counted_as_fixed", 0),
             note="ack counted as fixed in the hardening "
                  "audit; alarms every poll, ack is "
                  "never a fix")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["clean"]:
            emit("recovered",
                 note="previous poll rung-down, hardening "
                      "audit clean again; no baseline "
                      "was carried")
        else:
            emit("baseline", clean=snap["clean"],
                 severity_counts=snap["severity_counts"],
                 outcome_counts=snap["outcome_counts"],
                 partial_delivery=snap["partial_delivery"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return events
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    total_was = sum(before["findings_by_code"].values())
    total_now = sum(snap["findings_by_code"].values())
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now_n = snap["findings_by_code"].get(code, 0)
        if now_n > was:
            row = {"code": code,
                   "severity":
                       HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS[
                           code],
                   "was": was, "now": now_n}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now_n < was:
            resolved_codes.append(
                {"code": code, "was": was, "now": now_n})
    if new_codes:
        emit("new_finding", findings=new_codes,
             below_severity=below)
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes)
    growth = total_now - total_was
    if growth >= spec["finding_growth"]:
        emit("finding_growth", was=total_was, now=total_now,
             growth=growth,
             threshold=spec["finding_growth"],
             note="hardening-watch-delivery-audit findings grew at/above "
                  "the sealed threshold; ack is not a fix")
    if prev.get("rung_down") and snap["clean"]:
        emit("recovered",
             note="previous poll rung-down, hardening "
                  "audit clean again")
    if not events:
        emit("no_change", clean=snap["clean"],
             severity_counts=snap["severity_counts"],
             outcome_counts=snap["outcome_counts"],
             partial_delivery=snap["partial_delivery"],
             below_severity_new=below,
             note="no gated change; receipt-only, "
                  "nothing sent")
    return events


def watch_hardening_audit_watch_delivery_audit(
        audit_receipt=None, report=None,
        hardening_audit_watch_receipt=None, policy=None, *,
        previous=None, label=None, severities=None,
        finding_growth=None, prior_receipts=None,
        prior_delivery=None, now=None, clock=None):
    """Watch one hardening-watch-delivery-audit poll; receipt-only."""
    spec = _hardening_watch_delivery_audit_watch_spec(
        label, severities, finding_growth)
    prev = None
    if previous not in (None, ""):
        prev = _parse_previous_hardening_watch_delivery_audit_watch(previous)
    snap = None
    rung_reason = None
    receipt = None
    if audit_receipt not in (None, ""):
        raw = _unwrap_hardening_receipt(
            audit_receipt, "hardening_watch_delivery_audit_receipt")
        try:
            verified = verify_hardening_audit_watch_delivery_audit(
                raw, report=report,
                hardening_audit_watch_receipt=hardening_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            verified = {"valid": False}
        if not verified.get("valid"):
            rung_reason = "current_delivery_audit_hash_inconsistent"
        else:
            receipt = raw
    elif report not in (None, ""):
        try:
            audit = audit_hardening_audit_watch_delivery(
                report,
                hardening_audit_watch_receipt=hardening_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
            receipt = audit["hardening_watch_delivery_audit_receipt"]
        except ValueError:
            rung_reason = "current_delivery_audit_underivable"
    else:
        rung_reason = "no_current_delivery_audit_supplied"
    if receipt is not None:
        snap = _validate_hardening_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_snapshot(receipt))
        if snap is None:
            rung_reason = "current_delivery_audit_snapshot_inconsistent"
    events = _hardening_watch_delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    event_names = [e["event"] for e in events]
    carried = snap
    if carried is None and prev is not None:
        carried = prev.get("snapshot")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    core = {
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch",
        "spec": spec,
        "previous_hash":
            prev["previous_hash"] if prev else None,
        "previous_snapshot":
            prev.get("snapshot") if prev else None,
        "previous_rung_down":
            bool(prev and prev.get("rung_down")),
        "snapshot": carried,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "spec_changed": spec_changed,
        "events": events, "event_names": event_names,
        "delivery": "receipt_only_no_external_send",
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: receipt-only hardening "
                     "watch delivery audit watch; unkeyed sha256 "
                     "consistency only, not authenticity, "
                     "ack is not a fix and fixture is "
                     "not live",
    }
    receipt_out = {**core,
                   "watch_receipt_sha256": _sha(core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt_out,
            "hardening_watch_delivery_audit_watch_receipt": receipt_out,
            "valid": rung_reason is None
            and not (carried or {}).get("fixture_as_live")
            and not (carried or {}).get(
                "ack_counted_as_fixed"),
            "event_vocabulary":
                list(HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
            "plain_summary": (
                "hardening audit watch delivery audit watch: "
                + ", ".join(event_names)
                + "; receipt-only, ack is not a fix, "
                  "fixture is not live, watch sends "
                  "nothing."),
            "honesty": "comparison over caller-supplied "
                       "hardening-watch-delivery-audit evidence only; "
                       "a clean watch proves internal "
                       "consistency, not that a sender "
                       "told the truth"}


def verify_hardening_audit_watch_delivery_audit_watch(
        watch_receipt):
    """Re-derive a hardening-watch-delivery-audit-watch receipt."""
    receipt = _unwrap_hardening_receipt(
        watch_receipt, "hardening_watch_delivery_audit_watch_receipt")
    if not isinstance(receipt, dict) or receipt.get(
            "format") != \
            HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        raise ValueError(
            "hardening watch delivery audit watch delivery audit watch verify needs a "
            f"{HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
            "receipt; nothing is trusted without it")
    _refuse_secret_shaped(receipt,
                          "hardening audit watch delivery audit "
                          "watch receipt")
    findings = []
    core = {k: v for k, v in receipt.items() if k not in (
        "watch_receipt_sha256", "ok", "organ",
        "hardening_watch_delivery_audit_watch_receipt", "valid",
        "event_vocabulary", "plain_summary", "honesty")}
    if _sha(core) != receipt.get("watch_receipt_sha256"):
        findings.append("watch_receipt_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _sha(sealed):
        findings.append("spec_seal_mismatch")
    else:
        try:
            resealed = _hardening_watch_delivery_audit_watch_spec(
                spec.get("label"),
                spec.get("finding_severities"),
                spec.get("finding_growth"))
            if resealed != spec:
                findings.append("spec_outside_vocabulary")
        except ValueError:
            findings.append("spec_outside_vocabulary")
    if receipt.get("delivery") != \
            "receipt_only_no_external_send":
        findings.append("delivery_claim_forged")
    if receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    authority = receipt.get("authority")
    if not isinstance(authority, str) or not authority.startswith(
            "none:"):
        findings.append("forged_authority_claim")
    snap = receipt.get("snapshot")
    if snap is not None and \
            _validate_hardening_watch_delivery_audit_snapshot(snap) is None:
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and \
            _validate_hardening_watch_delivery_audit_snapshot(
                prev_snap) is None:
        findings.append("previous_snapshot_inconsistent")
    if not findings:
        prev = None
        if receipt.get("previous_hash") is not None:
            prev = {"snapshot": prev_snap,
                    "previous_hash":
                        receipt["previous_hash"],
                    "spec_hash": None,
                    "rung_down": bool(
                        receipt.get("previous_rung_down"))}
        current = None if receipt.get("rung_down") else snap
        events = _hardening_watch_delivery_audit_watch_events(
            spec, prev, current, receipt.get("rung_reason"))
        if events != receipt.get("events") or [
                e["event"] for e in events] != receipt.get(
                    "event_names"):
            findings.append("events_do_not_rederive")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_verify",
        "format":
            HARDENING_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "valid": not findings, "findings": findings,
        "event_names": receipt.get("event_names"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves internal "
                     "consistency only, not authenticity "
                     "or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit "
            "watch receipt re-derives: "
            f"valid={not findings}; ack is not a fix, "
            "fixture is not live and no authority is "
            "minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# successor (stacked on #242).  Hash-verified
# hardening-watch-delivery-audit-watch events (re-derived
# from the sealed spec and snapshots, never trusted)
# encoded for allowlisted channels (masked targets),
# attempted only through an injected sender seam: the
# tool/endpoint surface is plan/encode-only named with
# no sender (named rung-down, no external send claimed),
# strict authorize exactly True (plus external_authorized
# exactly True), dedupe/cooldown over caller-owned prior
# delivery without a sender call, bounded retry with
# injected-clock backoff and dead-letter, partial named,
# hash-chained receipts, proof encoded != handed_off !=
# received != acked, no_change quiet.  Plain words plan
# only; plan/deliver are POST-only, verify is a GET pure
# read.  Fixture is never live, ack is never fixed,
# secret-shaped input is refused without echo, verify
# recomputes and refuses forged authority, and the
# receipt hash is unkeyed sha256 consistency, not
# authenticity.  Distinct action names: the parallel
# proof chain (#173/#178/#185/#200/#206/#218/#223/#238)
# is untouched and no existing action changes meaning.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-receipt/1")
_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY = {
    "baseline": "low",
    "finding_resolved": "low",
    "recovered": "low",
    "finding_growth": "high",
    "rung_down": "high",
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
}


def _hardening_watch_delivery_audit_watch_receipt_of(value: Any) -> dict[str, Any]:
    """Hash-verified hardening watch receipt or refusal."""
    _refuse_secret_shaped(
        value, "hardening_watch_delivery_audit_watch_receipt")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_receipt must be "
                "an object or its JSON") from None
    if isinstance(value, dict) and isinstance(
            value.get("hardening_watch_delivery_audit_watch_receipt"),
            dict):
        value = value["hardening_watch_delivery_audit_watch_receipt"]
    if not isinstance(value, dict):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_receipt must be a "
            "hardening audit watch delivery audit watch receipt object")
    verified = (
        verify_hardening_audit_watch_delivery_audit_watch(
            value))
    if not verified.get("valid"):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_receipt does not "
            "re-derive ("
            + ", ".join(verified.get("findings") or [])
            + "); delivery refused, never encoded from "
            "unverified hardening-watch-delivery-audit-watch state")
    return value


def _hardening_watch_delivery_audit_watch_event_severity(
        event: dict[str, Any]) -> str:
    name = event.get("event")
    if name == "new_finding":
        severities = [row.get("severity") for row in
                      event.get("findings") or []
                      if isinstance(row, dict)]
        for severity in ALERT_SEVERITIES:
            if severity in severities:
                return severity
        return "high"
    return _HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY[name]


def _render_hardening_watch_delivery_audit_watch_delivery(
        kind: str, event: dict, severity: str,
        masked: str) -> Any:
    text = (f"Proof alert delivery hardening audit watch delivery audit watch "
            f"{event['event']} ({severity}) to {masked}; "
            "ack is not a fix, fixture is not live")
    if kind == "webhook_digest":
        return {"event": event["event"],
                "severity": severity, "text": text,
                "target_masked": masked,
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True}
    if kind == "email":
        return {"subject": "[proof hardening audit watch delivery audit watch] "
                           f"{event['event']} ({severity})",
                "body": text}
    if kind == "incident_queue":
        return text[:160]
    return text


def _verify_hardening_watch_delivery_audit_watch_delivery_chain(
        receipts: Any) -> list[dict]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) or len(receipts) > \
            MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "hardening watch delivery audit watch delivery receipts must be "
            f"a list of at most "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused, "
            "never truncated into a shorter history")
    _refuse_secret_shaped(
        receipts, "hardening watch delivery audit watch delivery receipts")
    prev = "genesis"
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict) or receipt.get(
                "format") != \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT \
                or receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or receipt.get("status") not in \
                ALERT_DELIVERY_STATUSES \
                or not _is_hash(receipt.get(
                    "envelope_sha256")):
            raise ValueError(
                "hardening watch delivery audit watch delivery chain broken "
                f"at receipt {index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"hardening watch delivery audit watch delivery receipt "
                f"{index} hash mismatch; tampered "
                "delivery history is refused")
        proof = receipt.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level \
                or receipt.get("ack_is_not_fixed") \
                is not True:
            raise ValueError(
                "hardening watch delivery audit watch delivery receipt "
                f"proof/claim inconsistent at {index}")
        live = receipt.get("status") == \
            "delivered_live" and not receipt.get(
                "fixture")
        if receipt.get("live") is not live:
            raise ValueError(
                "hardening watch delivery audit watch delivery live flag "
                "inconsistent; fixture is never live "
                f"at receipt {index}")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def _prior_hardening_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts: Any,
        prior_delivery: Any) -> list[dict]:
    extracted = None
    if prior_delivery not in (None, ""):
        _refuse_secret_shaped(
            prior_delivery, "hardening_watch_delivery_audit_watch_delivery_prior")
        value = prior_delivery
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError(
                    "hardening_watch_delivery_audit_watch_delivery_prior must "
                    "be a delivery report, a receipts "
                    "list or their JSON") from None
        if isinstance(value, dict):
            extracted = value.get("receipts")
            if extracted is None and isinstance(
                    value.get("delivery_report"), dict):
                extracted = value["delivery_report"].get(
                    "receipts")
        else:
            extracted = value
        if extracted is None:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_prior report "
                "carries no receipts; dedupe/cooldown "
                "cannot be derived")
    if prior_receipts is not None and extracted is not None \
            and prior_receipts != extracted:
        raise ValueError(
            "prior receipts and prior delivery disagree; "
            "send one caller-owned history, not two")
    return _verify_hardening_watch_delivery_audit_watch_delivery_chain(
        extracted if extracted is not None
        else prior_receipts)


def _plan_hardening_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None, clock: Any = None,
        include_target: bool = False) -> dict[str, Any]:
    receipt = _hardening_watch_delivery_audit_watch_receipt_of(
        hardening_watch_delivery_audit_watch_receipt)
    _refuse_secret_shaped(policy, "delivery policy")
    parsed = _watch_delivery_policy(policy)
    chain = _prior_hardening_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts, prior_delivery)
    moment = _watch_delivery_now(clock, now)
    delivered_hashes = {
        r["envelope_sha256"] for r in chain
        if r.get("status") in ("delivered_live",
                               "delivered_fixture")}
    delivered_keys = {
        (r.get("watch_receipt_sha256"), r.get("event"),
         r.get("channel_id"), r.get("target_ref_sha256"))
        for r in chain if r.get("status") in (
            "delivered_live", "delivered_fixture")}
    attempts: dict[str, int] = {}
    last_attempt: dict[str, datetime] = {}
    for row in chain:
        attempts[row["envelope_sha256"]] = attempts.get(
            row["envelope_sha256"], 0) + 1
        if row.get("status") in _WATCH_ATTEMPT_STATUSES:
            key = row.get("cooldown_key") or _cooldown_key(
                row.get("event"), row.get("channel_id"),
                row.get("target_ref_sha256"))
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            if key not in last_attempt or \
                    at > last_attempt[key]:
                last_attempt[key] = at
    min_index = ALERT_SEVERITIES.index(
        parsed["min_severity"])
    envelopes: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for index, event in enumerate(receipt["events"]):
        name = event["event"]
        if name == "no_change":
            decisions.append({
                "event_index": index, "event": name,
                "severity": "low",
                "decision": "quiet_no_change_no_delivery"})
            continue
        severity = _hardening_watch_delivery_audit_watch_event_severity(event)
        if ALERT_SEVERITIES.index(severity) > min_index:
            decisions.append({
                "event_index": index, "event": name,
                "severity": severity,
                "decision": "below_min_severity"})
            continue
        channel_ids = [c["channel_id"]
                       for c in parsed["channels"].values()
                       if c["enabled"]
                       and severity in c["severities"]]
        decisions.append({
            "event_index": index, "event": name,
            "severity": severity, "decision": "deliver",
            "channel_ids": channel_ids})
        for channel_id in channel_ids:
            channel = parsed["channels"][channel_id]
            masked = _mask_watch_target(
                channel["kind"], channel["target_ref"])
            rendered = _render_hardening_watch_delivery_audit_watch_delivery(
                channel["kind"], event, severity, masked)
            cooldown_key = _cooldown_key(
                name, channel_id,
                channel["target_ref_sha256"])
            envelope_body = {
                "format":
                    HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
                "watch_receipt_sha256":
                    receipt["watch_receipt_sha256"],
                "event_index": index, "event": name,
                "event_sha256": _sha(event),
                "severity": severity,
                "channel_id": channel_id,
                "channel_kind": channel["kind"],
                "renderer": WATCH_DELIVERY_RENDERERS[
                    channel["kind"]],
                "target_masked": masked,
                "target_ref_sha256":
                    channel["target_ref_sha256"],
                "rendered_sha256": _sha(rendered),
                "dedupe_key": _sha({
                    "watch": receipt["watch_receipt_sha256"],
                    "event": name,
                    "channel_id": channel_id,
                    "target": channel["target_ref_sha256"]}),
                "cooldown_key": cooldown_key,
                "fixture": parsed["fixture"],
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True,
            }
            envelope_sha = _sha(envelope_body)
            duplicate = envelope_sha in delivered_hashes \
                or (receipt["watch_receipt_sha256"], name,
                    channel_id,
                    channel["target_ref_sha256"]) \
                in delivered_keys
            cooled_until = None
            if parsed["cooldown_s"] > 0 and not duplicate:
                last = last_attempt.get(cooldown_key)
                if last is not None and (
                        moment - last).total_seconds() \
                        < parsed["cooldown_s"]:
                    cooled_until = (
                        last + timedelta(
                            seconds=parsed["cooldown_s"])
                    ).isoformat()
            envelope = {
                **envelope_body,
                "envelope_sha256": envelope_sha,
                "rendered": rendered,
                "duplicate_of_delivered": duplicate,
                "suppressed_cooldown":
                    cooled_until is not None,
                "cooldown_until": cooled_until,
                "prior_attempts":
                    attempts.get(envelope_sha, 0),
            }
            if include_target:
                envelope["target_ref"] = channel["target_ref"]
            envelopes.append(envelope)
    if len(envelopes) > MAX_ALERT_ENVELOPES:
        raise ValueError(
            f"{len(envelopes)} envelopes exceeds cap "
            f"{MAX_ALERT_ENVELOPES}; refused, never "
            "truncated into a quieter delivery")
    plan: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_plan",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "watch_receipt_sha256":
            receipt["watch_receipt_sha256"],
        "event_names": list(receipt["event_names"]),
        "delivery": "planned_only_no_external_send",
        "channels": [{
            "channel_id": c["channel_id"],
            "kind": c["kind"],
            "renderer": WATCH_DELIVERY_RENDERERS[c["kind"]],
            "target_masked": _mask_watch_target(
                c["kind"], c["target_ref"]),
            "target_ref_sha256": c["target_ref_sha256"],
            "severities": c["severities"],
            "enabled": c["enabled"]}
            for c in parsed["channels"].values()],
        "min_severity": parsed["min_severity"],
        "policy": {
            "cooldown_s": parsed["cooldown_s"],
            "max_attempts": parsed["max_attempts"],
            "retry_backoff_s": parsed["retry_backoff_s"],
            "fixture": parsed["fixture"]},
        "decisions": decisions, "envelopes": envelopes,
        "envelopes_total": len(envelopes),
        "duplicates": sum(
            1 for e in envelopes
            if e["duplicate_of_delivered"]),
        "suppressed_cooldown": sum(
            1 for e in envelopes
            if e["suppressed_cooldown"]),
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else "genesis"),
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "plain_summary": (
            f"{len(envelopes)} hardening audit watch delivery audit watch "
            f"delivery envelope(s) planned for events "
            f"{receipt['event_names']}; no_change is "
            "quiet, encoded is not handed_off, received "
            "or acked, ack is never a fix, fixture is "
            "never live, and nothing has been sent."),
        "honesty": "planning sends nothing; delivery "
                   "exists only through an operator-"
                   "injected sender, targets are masked "
                   "outside the sender envelope, fixture "
                   "delivery is never live, and an "
                   "acknowledgement is never a fix",
    }
    plan["plan_receipt_sha256"] = _sha({
        "watch": plan["watch_receipt_sha256"],
        "envelopes": [e["envelope_sha256"]
                      for e in envelopes],
        "decisions": decisions, "policy": plan["policy"],
        "chain_head": plan["chain_head_sha256"]})
    return plan


def plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Plan hardening-watch-delivery-audit-watch envelopes; sends nothing."""
    return _plan_hardening_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock)


def deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch(
        hardening_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        authorized: bool = False,
        external_authorized: bool = False,
        sender: Any = None,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Attempt delivery via the injected sender only.

    Strict-bool authorization gates the sender; no
    sender, a raising sender or an invalid result is a
    named rung-down per envelope, never a claimed send.
    Duplicate and cooldown-suppressed envelopes skip
    the sender.  Failed/nacked/rung-down attempts retry
    up to the policy max_attempts bound with exponential
    nominal backoff from the injected clock (no sleep,
    no scheduler claimed); exhausted failed/nacked
    envelopes dead-letter.  Handed_off and received are
    not acked, only acked acks, and ack is never a fix.
    A fixture policy with a live sender label is refused
    by name.  Every outcome appends a hash-chained
    receipt carrying the masked target only.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    if sender is not None and not callable(sender):
        raise ValueError("sender must be a callable or None")
    plan = _plan_hardening_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock, include_target=True)
    bounds = plan["policy"]
    chain = _prior_hardening_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts, prior_delivery)
    receipts = list(chain)
    outcomes: list[dict[str, Any]] = []
    retry_plan: list[dict[str, Any]] = []

    def record(envelope, status, detail, attempt=0, *,
               handed_off=False, received=False,
               acked=False, evidence_label=None,
               provider_ref=None, retry_at=None):
        if len(receipts) >= MAX_ALERT_DELIVERY_RECEIPTS:
            raise ValueError(
                "hardening watch delivery audit watch delivery chain would "
                f"exceed cap {MAX_ALERT_DELIVERY_RECEIPTS}; "
                "refused")
        level = ("acked" if acked else
                 "received" if received else
                 "handed_off" if handed_off else "encoded")
        body = {
            "format":
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT,
            "seq": len(receipts) + 1,
            "envelope_sha256": envelope["envelope_sha256"],
            "dedupe_key": envelope["dedupe_key"],
            "cooldown_key": envelope["cooldown_key"],
            "watch_receipt_sha256":
                envelope["watch_receipt_sha256"],
            "event_index": envelope["event_index"],
            "event": envelope["event"],
            "event_sha256": envelope["event_sha256"],
            "severity": envelope["severity"],
            "channel_id": envelope["channel_id"],
            "channel_kind": envelope["channel_kind"],
            "renderer": envelope["renderer"],
            "target_masked": envelope["target_masked"],
            "target_ref_sha256":
                envelope["target_ref_sha256"],
            "rendered_sha256": envelope["rendered_sha256"],
            "status": status, "detail": detail[:500],
            "attempt": attempt, "retry_at": retry_at,
            "evidence_label": evidence_label,
            "fixture": bool(envelope["fixture"]
                            or evidence_label == "fixture"),
            "live": status == "delivered_live"
                    and not envelope["fixture"],
            "proof": {"encoded": True,
                      "handed_off": handed_off,
                      "received": received, "acked": acked,
                      "level": level},
            "ack_is_not_fixed": True,
            "provider_ref": (str(provider_ref)[:256]
                             if provider_ref else None),
            "attempted_at": _watch_delivery_now(
                clock, now).isoformat(),
            "prev_receipt_sha256": (
                receipts[-1]["receipt_sha256"] if receipts
                else "genesis"),
        }
        receipt = {**body, "receipt_sha256": _sha(body)}
        receipts.append(receipt)
        return receipt

    def finish(envelope, receipt):
        outcomes.append({
            "envelope_sha256": envelope["envelope_sha256"],
            "channel_id": envelope["channel_id"],
            "event": envelope["event"],
            "severity": envelope["severity"],
            "target_masked": envelope["target_masked"],
            "status": receipt["status"],
            "detail": receipt["detail"],
            "attempts": receipt["attempt"],
            "proof_level": receipt["proof"]["level"],
            "evidence_label": receipt["evidence_label"],
            "live": receipt["live"],
            "fixture": receipt["fixture"],
            "receipt_sha256": receipt["receipt_sha256"]})

    for envelope in plan["envelopes"]:
        if envelope["duplicate_of_delivered"]:
            finish(envelope, record(
                envelope, "duplicate_skipped",
                "envelope already delivered in the prior "
                "delivery; sender not called again"))
            continue
        if envelope["suppressed_cooldown"]:
            finish(envelope, record(
                envelope, "suppressed_cooldown",
                "cooldown: prior attempt inside "
                f"{bounds['cooldown_s']}s cooldown until "
                f"{envelope['cooldown_until']}; sender "
                "not called"))
            continue
        if authorized is not True:
            finish(envelope, record(
                envelope, "blocked_unauthorized",
                "delivery requires authorized to be "
                "exactly True; sender not called"))
            continue
        if external_authorized is not True:
            finish(envelope, record(
                envelope,
                "blocked_external_authorization_required",
                "external delivery requires "
                "external_authorized to be exactly True; "
                "sender not called"))
            continue
        if sender is None:
            finish(envelope, record(
                envelope, "rung_down_no_sender_injected",
                "no sender injected: delivery rung is "
                "down, nothing was sent and nothing is "
                "claimed sent"))
            continue
        final = None
        for attempt in range(1, bounds["max_attempts"] + 1):
            sender_envelope = {
                k: v for k, v in envelope.items()
                if k not in ("duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
            sender_envelope["attempt"] = attempt
            try:
                result = sender(sender_envelope)
            except Exception as exc:
                status = "rung_down_sender_exception"
                detail = (f"sender raised "
                          f"{type(exc).__name__}; nothing "
                          "is claimed sent")
                label = ("fixture" if bounds["fixture"]
                         else None)
                handed = received = acked = False
                provider_ref = None
            else:
                valid = isinstance(result, dict) \
                    and result.get("status") in (
                        "delivered", "handed_off",
                        "received", "acked", "nacked",
                        "failed") \
                    and result.get("evidence_label") in (
                        "live", "fixture")
                provider_ref = (result.get("provider_ref")
                                if valid else None)
                if valid and provider_ref is not None and (
                        not isinstance(provider_ref, str)
                        or len(provider_ref) > 256):
                    valid = False
                    provider_ref = None
                if valid:
                    try:
                        _refuse_secret_shaped(
                            provider_ref, "provider_ref")
                    except ValueError:
                        valid = False
                        provider_ref = None
                if not valid:
                    status = "rung_down_sender_result_invalid"
                    detail = (
                        "sender result must name status "
                        "delivered|handed_off|received|"
                        "acked|nacked|failed and "
                        "evidence_label live|fixture; "
                        "nothing is claimed sent")
                    label = ("fixture" if bounds["fixture"]
                             else None)
                    handed = received = acked = False
                elif bounds["fixture"] and result[
                        "evidence_label"] == "live":
                    status = "failed"
                    detail = ("fixture_as_live_refused: "
                              "fixture delivery is never "
                              "live; nothing is claimed "
                              "delivered live")
                    label = "fixture"
                    handed = received = acked = False
                    provider_ref = None
                else:
                    label = result["evidence_label"]
                    raw_detail = str(
                        result.get("detail") or "")
                    try:
                        _refuse_secret_shaped(
                            raw_detail, "sender detail")
                    except ValueError:
                        raw_detail = (
                            "detail withheld: secret-shaped")
                    sender_status = result["status"]
                    handed = sender_status in (
                        "handed_off", "received", "acked",
                        "delivered", "nacked")
                    received = sender_status in (
                        "received", "acked", "delivered",
                        "nacked")
                    acked = sender_status == "acked"
                    if sender_status in ("delivered",
                                         "acked"):
                        status = (
                            "delivered_live"
                            if label == "live"
                            else "delivered_fixture")
                    else:
                        status = sender_status
                    detail = raw_detail or (
                        f"sender reported {sender_status}")
                    if label == "fixture" and status == \
                            "delivered_fixture":
                        detail += ("; fixture delivery is "
                                   "not live delivery")
                    if acked:
                        detail += "; ack is not a fix"
            retryable = status in (
                "failed", "nacked",
                "rung_down_sender_exception",
                "rung_down_sender_result_invalid")
            retry_at = None
            if retryable and attempt < bounds["max_attempts"]:
                backoff = bounds["retry_backoff_s"] * (
                    2 ** (attempt - 1))
                retry_at = (_watch_delivery_now(clock, now)
                            + timedelta(seconds=backoff)
                            ).isoformat()
                retry_plan.append({
                    "envelope_sha256":
                        envelope["envelope_sha256"],
                    "channel_id": envelope["channel_id"],
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "backoff_s": backoff,
                    "retry_at": retry_at})
            final = record(
                envelope, status, detail, attempt,
                handed_off=handed, received=received,
                acked=acked, evidence_label=label,
                provider_ref=provider_ref,
                retry_at=retry_at)
            if not retryable:
                break
            if attempt == bounds["max_attempts"] \
                    and bounds["max_attempts"] > 1 \
                    and status in ("failed", "nacked"):
                final = record(
                    envelope, "dead_letter",
                    "bounded attempts exhausted "
                    f"({bounds['max_attempts']}); "
                    "dead-lettered, ack is not fixed and "
                    "nothing is claimed delivered",
                    attempt, handed_off=handed,
                    received=received,
                    evidence_label=label)
        finish(envelope, final)
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
    delivered_live = counts.get("delivered_live", 0)
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    public_envelopes = [{
        k: v for k, v in envelope.items()
        if k != "target_ref"}
        for envelope in plan["envelopes"]]
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_deliver",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": _watch_delivery_now(
            clock, now).isoformat(),
        "watch_receipt_sha256":
            plan["watch_receipt_sha256"],
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "event_names": plan["event_names"],
        "decisions": plan["decisions"],
        "envelopes": public_envelopes,
        "envelopes_total": len(public_envelopes),
        "authorized": authorized,
        "external_authorized": external_authorized,
        "sender_injected": sender is not None,
        "policy": bounds,
        "delivery": (
            "delivered_live_via_injected_sender"
            if delivered_live else
            "no_live_delivery_claimed"),
        "live_deliveries": delivered_live,
        "fixture_deliveries": counts.get(
            "delivered_fixture", 0),
        "partial_delivery": partial,
        "retry_plan": retry_plan,
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "outcome_counts": counts, "outcomes": outcomes,
        "receipts": receipts, "prior_receipts": len(chain),
        "chain_head_sha256": (
            receipts[-1]["receipt_sha256"] if receipts
            else "genesis"),
        "authority": "none: unkeyed hash receipts over "
                     "sender-reported outcomes, not a "
                     "signature and not live-delivery "
                     "proof beyond the sender label",
        "plain_summary": (
            f"hardening audit watch delivery audit watch delivery: "
            f"{counts or 'no envelopes'} for events "
            f"{plan['event_names']}"
            f"{' partial' if partial else ''}; encoded "
            "is not handed_off, received or acked, ack "
            "is never a fix, fixture is never live."),
        "honesty": "the organ sends nothing itself; live "
                   "delivery is claimed only for a sender "
                   "result labelled live on a non-fixture "
                   "policy, fixture delivery stays "
                   "fixture, blocked/suppressed/rung-down "
                   "envelopes were not sent, and retry "
                   "times are nominal (no sleep, no "
                   "scheduler)",
    }
    report["report_receipt_sha256"] = _sha({
        "plan": report["plan_receipt_sha256"],
        "outcomes": outcomes, "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": report["chain_head_sha256"]})
    return report


def verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery(
        report: Any,
        hardening_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch-delivery-audit-watch delivery report.

    Forged fixed/external/scheduler/persistence claims,
    ack-as-fixed, fixture-as-live, broken chains, wrong
    counts/partial/proof and envelopes that do not
    re-derive from watch receipt + policy are refused
    by name (ValueError), never rounded to valid.
    """
    _refuse_secret_shaped(
        report, "hardening_watch_delivery_audit_watch_delivery_report")
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_report must "
                "be an object or its JSON") from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_report must be a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; nothing is trusted without it")
    for claim in ("fixed_claimed", "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim) is not False:
            raise ValueError(
                f"forged authority claim {claim}; "
                "delivery mints no such authority")
    if report.get("ack_is_not_fixed") is not True:
        raise ValueError(
            "ack_counted_as_fixed: ack is never a fix")
    authority = report.get("authority")
    if not isinstance(authority, str) or not \
            authority.startswith("none:"):
        raise ValueError("forged authority claim")
    chain = _verify_hardening_watch_delivery_audit_watch_delivery_chain(
        report.get("receipts"))
    if chain and report.get("chain_head_sha256") != \
            chain[-1]["receipt_sha256"]:
        raise ValueError("chain_head_mismatch")
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        raise ValueError("outcomes_not_a_list")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            raise ValueError(
                "outcome status outside vocabulary")
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("fixture") and outcome.get("live"):
            raise ValueError(
                "fixture_as_live: fixture is never live")
    if report.get("outcome_counts") != counts:
        raise ValueError("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        raise ValueError("partial_delivery_mismatch")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        raise ValueError("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        raise ValueError("fixture_deliveries_mismatch")
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        raise ValueError("envelopes_not_a_list")
    if report.get("envelopes_total") != len(envelopes):
        raise ValueError("envelopes_total_mismatch")
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            raise ValueError("envelope_not_an_object")
        if "target_ref" in envelope:
            raise ValueError(
                "raw_target_in_report: targets stay "
                "masked outside the sender envelope")
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            raise ValueError("envelope_hash_mismatch")
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            raise ValueError("channel_outside_allowlist")
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) or \
                "***" not in masked:
            raise ValueError("masked_target_missing")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        raise ValueError("report_receipt_hash_mismatch")
    rederived = False
    if hardening_watch_delivery_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_watch_delivery_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            raise ValueError(
                "re-derive needs both the hardening "
                "audit watch receipt and the policy")
        plan = _plan_hardening_watch_delivery_audit_watch_delivery(
            hardening_watch_delivery_audit_watch_receipt, policy,
            prior_receipts=prior_receipts,
            prior_delivery=prior_delivery, now=now,
            clock=clock)
        if [e["envelope_sha256"] for e in
                plan["envelopes"]] != [
                e.get("envelope_sha256")
                for e in envelopes]:
            raise ValueError("envelopes_do_not_rederive")
        if report.get("watch_receipt_sha256") != \
                plan["watch_receipt_sha256"]:
            raise ValueError("watch_receipt_hash_mismatch")
        rederived = True
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "valid": True, "findings": [],
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery report "
            "re-derives; ack is not a fix, fixture is "
            "not live and no authority is minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit successor (stacked on #254).  Read-only audit +
# verify of the PR254 hardening-watch delivery-audit-watch
# delivery report: hash recomputation (report, envelope,
# rendered, chain head), completeness (planned + final
# receipt + outcome per envelope), dedupe/cooldown/retry
# bounds re-derived, fixture-as-live / ack-as-fixed /
# no_change-delivered critical in a closed findings
# vocabulary, secret-shaped evidence a finding by code
# only, never echoed.  Plain-word + endpoint GET pure-read
# parity; plan/deliver stay POST-only, prior/now POST-only.
# The audit sends nothing; fixture is never live, ack is
# never fixed, and the receipt hash is unkeyed sha256
# consistency, not authenticity.  Distinct action names:
# the parallel proof chain (#173/#178/#185/#200/#206/
# #218/#223/#238) is untouched.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-"
    "delivery-audit-watch-delivery-audit/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = {
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
    "no_change_delivered": "critical",
    "raw_target_in_report": "critical",
    "masked_target_raw_echo": "critical",
    "secret_or_path_present": "critical",
    "forged_authority_claim": "critical",
    "receipt_chain_broken": "critical",
    "duplicate_resent": "critical",
    "report_hash_mismatch": "high",
    "chain_head_mismatch": "high",
    "envelope_hash_mismatch": "high",
    "channel_outside_allowlist": "high",
    "renderer_mismatch": "high",
    "masked_target_mismatch": "high",
    "envelopes_do_not_rederive": "high",
    "rederive_inputs_refused": "high",
    "watch_hash_mismatch": "high",
    "missing_planned_receipt": "high",
    "missing_final_receipt": "high",
    "outcome_without_envelope": "high",
    "receipt_without_envelope": "high",
    "outcome_counts_mismatch": "high",
    "partial_delivery_mismatch": "high",
    "live_deliveries_mismatch": "high",
    "fixture_deliveries_mismatch": "high",
    "retry_bound_exceeded": "high",
    "dead_letter_missing": "high",
    "proof_level_inconsistent": "high",
    "bounds_outside_vocabulary": "high",
    "cooldown_violation": "high",
    "cooldown_suppression_unjustified": "high",
    "attempt_sequence_inconsistent": "medium",
    "suppressed_without_reason": "medium",
    "incomplete_delivery": "medium",
    "partial_delivery": "medium",
    "envelopes_total_mismatch": "medium",
}


def _hardening_watch_delivery_audit_watch_delivery_audit_finding(
        findings: list, code: str, *,
        envelope: Any = None,
        channel: Any = None) -> None:
    findings.append({
        "code": code,
        "severity":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[code],
        "envelope_sha256": envelope if isinstance(
            envelope, str) and re.fullmatch(
                r"[0-9a-f]{64}", envelope) else None,
        "channel_id": channel if isinstance(
            channel, str) and re.fullmatch(
                r"[A-Za-z0-9_.\-]{1,64}", channel)
            else None})


def audit_hardening_audit_watch_delivery_audit_watch_delivery(
        report: Any,
        hardening_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Audit a hardening-watch delivery-audit-watch
    delivery report read-only.

    Distinct from the parallel delivery-audit chain: this
    audits only the hardening audit-watch delivery
    audit-watch delivery report of the stacked successor.  Hash recomputation (report,
    envelope, rendered, chain head), completeness (every
    envelope carries a planned/first receipt and a final
    receipt matching its outcome; no outcome or new
    receipt without an envelope), dedupe (a delivered
    envelope never re-sent) and cooldown (no sender
    attempt inside the sealed window, suppression only
    when justified) are re-derived.  Fixture-as-live,
    ack-as-fixed and a delivered no_change are critical.
    Findings are a closed vocabulary; secret-shaped
    evidence is a finding by code only, never echoed.
    The audit sends nothing and its receipt is an
    unkeyed consistency hash, not authenticity.
    """
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening watch delivery audit-watch delivery audit needs a "
                "delivery report object or its JSON"
            ) from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening watch delivery audit-watch delivery audit needs a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; no report is invented")
    findings: list[dict[str, Any]] = []

    def find(code, **kw):
        _hardening_watch_delivery_audit_watch_delivery_audit_finding(
            findings, code, **kw)

    try:
        _refuse_secret_shaped(
            report, "hardening watch delivery report")
    except ValueError:
        find("secret_or_path_present")
    if _hardening_raw_target_present(report):
        find("raw_target_in_report")
    for claim in ("signed", "authenticated", "signature",
                  "authority_granted", "fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim):
            find("forged_authority_claim")
    if report.get("ack_is_not_fixed") is not True:
        find("ack_counted_as_fixed")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        find("forged_authority_claim")
    bounds = report.get("policy") \
        if isinstance(report.get("policy"), dict) else {}
    cooldown_s = bounds.get("cooldown_s", 0)
    max_attempts = bounds.get("max_attempts", 1)
    backoff_s = bounds.get("retry_backoff_s", 60)
    fixture_policy = bounds.get("fixture", False)
    bounds_ok = (
        isinstance(cooldown_s, int)
        and not isinstance(cooldown_s, bool)
        and 0 <= cooldown_s <= MAX_WATCH_DELIVERY_COOLDOWN_S
        and isinstance(max_attempts, int)
        and not isinstance(max_attempts, bool)
        and 1 <= max_attempts <= MAX_WATCH_DELIVERY_ATTEMPTS
        and isinstance(backoff_s, int)
        and not isinstance(backoff_s, bool)
        and 0 <= backoff_s <= MAX_WATCH_DELIVERY_BACKOFF_S
        and isinstance(fixture_policy, bool))
    if not bounds_ok:
        find("bounds_outside_vocabulary")
        cooldown_s = cooldown_s if isinstance(
            cooldown_s, int) and not isinstance(
                cooldown_s, bool) and 0 <= cooldown_s \
            <= MAX_WATCH_DELIVERY_COOLDOWN_S else 0
        max_attempts = max_attempts if isinstance(
            max_attempts, int) and not isinstance(
                max_attempts, bool) and 1 <= max_attempts \
            <= MAX_WATCH_DELIVERY_ATTEMPTS \
            else MAX_WATCH_DELIVERY_ATTEMPTS
        fixture_policy = fixture_policy is True
    try:
        chain = _verify_hardening_watch_delivery_audit_watch_delivery_chain(
            report.get("receipts"))
    except ValueError:
        chain = [row for row in (
            report.get("receipts") or [])
            if isinstance(row, dict)] \
            if isinstance(report.get("receipts"), list) \
            else []
        find("receipt_chain_broken")
    if (chain and report.get("chain_head_sha256") !=
            chain[-1].get("receipt_sha256")) or (
            not chain and report.get(
                "chain_head_sha256") not in (None, "genesis")):
        find("chain_head_mismatch")
    prior_count = report.get("prior_receipts")
    if not isinstance(prior_count, int) \
            or isinstance(prior_count, bool) \
            or not 0 <= prior_count <= len(chain):
        prior_count = 0
        if chain:
            find("receipt_without_envelope")
    new_receipts = chain[prior_count:]
    prior_receipts_rows = chain[:prior_count]
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        envelopes = []
        find("envelopes_total_mismatch")
    if report.get("envelopes_total") != len(envelopes):
        find("envelopes_total_mismatch")
    envelope_hashes: list[Any] = []
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            find("envelope_hash_mismatch")
            continue
        envelope_hashes.append(
            envelope.get("envelope_sha256"))
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            find("envelope_hash_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            find("channel_outside_allowlist",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif envelope.get("renderer") != \
                WATCH_DELIVERY_RENDERERS[
                    envelope["channel_kind"]]:
            find("renderer_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) \
                or "***" not in masked:
            find("masked_target_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif _HARDENING_EMAIL_RE.search(masked) or \
                _HARDENING_EMAIL_RE.search(
                    json.dumps(
                        envelope.get("rendered"),
                        default=str)):
            find("masked_target_raw_echo",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("fixture") and \
                envelope.get("live"):
            find("fixture_as_live",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        outcomes = []
        find("outcome_counts_mismatch")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            find("outcome_counts_mismatch")
            continue
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("envelope_sha256") not in \
                envelope_hashes:
            find("outcome_without_envelope",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("event") == "no_change" and \
                outcome.get("status") in \
                _HARDENING_DELIVERY_AUDIT_DELIVERED:
            find("no_change_delivered",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("fixture") and outcome.get("live"):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("status") == "delivered_live" \
                and (outcome.get("fixture")
                     or fixture_policy):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
    if report.get("outcome_counts") != counts:
        find("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in
                    _HARDENING_DELIVERY_AUDIT_DELIVERED)
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        find("partial_delivery_mismatch")
    elif partial:
        find("partial_delivery")
    if outcomes and not delivered and any(
            o.get("status") in (
                "failed", "nacked", "dead_letter")
            for o in outcomes if isinstance(o, dict)):
        find("incomplete_delivery")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        find("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        find("fixture_deliveries_mismatch")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        find("report_hash_mismatch")
    # Completeness + dedupe/cooldown/retry over receipts.
    by_envelope: dict[Any, list[dict]] = {}
    for row in new_receipts:
        by_envelope.setdefault(
            row.get("envelope_sha256"), []).append(row)
        if row.get("envelope_sha256") not in \
                envelope_hashes:
            find("receipt_without_envelope",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("fixture") and row.get("live"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("status") == "delivered_live" \
                and row.get("fixture"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        proof = row.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level:
            find("proof_level_inconsistent",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
    prior_delivered = {
        row.get("envelope_sha256")
        for row in prior_receipts_rows
        if row.get("status") in (
            "delivered_live", "delivered_fixture")}
    outcome_by_envelope = {
        o.get("envelope_sha256"): o for o in outcomes
        if isinstance(o, dict)}
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            continue
        sha = envelope.get("envelope_sha256")
        rows = by_envelope.get(sha) or []
        if not rows:
            find("missing_planned_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            continue
        outcome = outcome_by_envelope.get(sha)
        if outcome is None or rows[-1].get(
                "receipt_sha256") != outcome.get(
                    "receipt_sha256") or rows[-1].get(
                        "status") != outcome.get("status"):
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        attempts = [row.get("attempt") for row in rows
                    if isinstance(row.get("attempt"), int)
                    and not isinstance(
                        row.get("attempt"), bool)
                    and row.get("attempt", 0) > 0]
        if attempts and max(attempts) > max_attempts:
            find("retry_bound_exceeded",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if attempts != sorted(attempts) or (
                attempts and attempts[0] != 1):
            find("attempt_sequence_inconsistent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        final_status = rows[-1].get("status")
        if final_status in ("failed", "nacked") \
                and max_attempts > 1 and attempts \
                and max(attempts) >= max_attempts:
            find("dead_letter_missing",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if sha in prior_delivered and any(
                row.get("status") in
                _WATCH_ATTEMPT_STATUSES for row in rows):
            find("duplicate_resent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if final_status == "suppressed_cooldown":
            if not envelope.get("suppressed_cooldown") \
                    or not envelope.get("cooldown_until"):
                find("cooldown_suppression_unjustified",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
            if not str(rows[-1].get("detail") or ""):
                find("suppressed_without_reason",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
    if cooldown_s > 0:
        last_attempt: dict[Any, tuple] = {}
        for row in chain:
            if row.get("status") not in \
                    _WATCH_ATTEMPT_STATUSES:
                continue
            key = row.get("cooldown_key")
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            previous = last_attempt.get(key)
            if previous is not None and \
                    previous[1] != row.get(
                        "envelope_sha256") and \
                    0 <= (at - previous[0]
                          ).total_seconds() < cooldown_s \
                    and row in new_receipts:
                find("cooldown_violation",
                     envelope=row.get("envelope_sha256"),
                     channel=row.get("channel_id"))
            last_attempt[key] = (
                at, row.get("envelope_sha256"))
    rederived = False
    if hardening_watch_delivery_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_watch_delivery_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            find("rederive_inputs_refused")
        else:
            try:
                plan = _plan_hardening_watch_delivery_audit_watch_delivery(
                    hardening_watch_delivery_audit_watch_receipt, policy,
                    prior_receipts=prior_receipts,
                    prior_delivery=prior_delivery,
                    now=now, clock=clock)
                if [e["envelope_sha256"] for e in
                        plan["envelopes"]] != \
                        envelope_hashes:
                    find("envelopes_do_not_rederive")
                if report.get("watch_receipt_sha256") != \
                        plan["watch_receipt_sha256"]:
                    find("watch_hash_mismatch")
                rederived = True
            except ValueError:
                find("rederive_inputs_refused")
    severity_counts: dict[str, int] = {}
    for finding in findings:
        severity_counts[finding["severity"]] = \
            severity_counts.get(finding["severity"], 0) + 1
    audit_core = {
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit",
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            report.get("watch_receipt_sha256"),
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "envelopes_total": len(envelopes),
        "outcomes_total": len(outcomes),
        "receipts_total": len(chain),
        "prior_receipts": prior_count,
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "findings": findings,
        "severity_counts": severity_counts,
        "clean": not findings,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: unkeyed hash audit receipt "
                     "over recomputation, consistency "
                     "only, not authenticity",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery audit: "
            f"{len(findings)} finding(s) "
            f"{severity_counts or 'clean'}; encoded is "
            "not handed_off, received or acked, ack is "
            "never a fix, fixture is never live, "
            "no_change stays quiet and the audit "
            "sends nothing."),
    }
    receipt = {**audit_core,
               "audit_receipt_sha256": _sha(audit_core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt,
            "hardening_watch_delivery_audit_watch_delivery_audit_receipt":
                receipt}


def verify_hardening_audit_watch_delivery_audit_watch_delivery_audit(
        audit_receipt: Any, report: Any = None,
        hardening_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch delivery audit receipt.

    Forged authority/ack/fixture claims, findings outside
    the closed vocabulary or with forged severity, and
    counts that do not recompute are findings, never
    rounded to valid.  With the report, the audit is
    re-run and its findings must match exactly.
    """
    if isinstance(audit_receipt, str):
        try:
            audit_receipt = json.loads(audit_receipt)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_receipt "
                "must be an object or its JSON") from None
    if isinstance(audit_receipt, dict) and isinstance(
            audit_receipt.get(
                "hardening_watch_delivery_audit_watch_delivery_audit_receipt"),
            dict):
        audit_receipt = audit_receipt[
            "hardening_watch_delivery_audit_watch_delivery_audit_receipt"]
    if not isinstance(audit_receipt, dict) \
            or audit_receipt.get("format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_receipt "
            "must be a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
            "receipt; nothing is trusted without it")
    try:
        _refuse_secret_shaped(
            audit_receipt,
            "hardening_watch_delivery_audit_watch_delivery_audit_receipt")
    except ValueError:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_receipt "
            "carries secret-shaped evidence; verify "
            "refuses and never echoes it") from None
    findings: list[str] = []
    core = {k: v for k, v in audit_receipt.items()
            if k not in ("audit_receipt_sha256", "ok",
                         "organ",
                         "hardening_watch_delivery_"
                         "audit_receipt")}
    if _sha(core) != audit_receipt.get(
            "audit_receipt_sha256"):
        findings.append("audit_hash_mismatch")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if audit_receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    if audit_receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    authority = audit_receipt.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        findings.append("forged_authority_claim")
    rows = audit_receipt.get("findings")
    if not isinstance(rows, list):
        findings.append("findings_not_a_list")
        rows = []
    severity_counts: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS:
            findings.append("finding_outside_vocabulary")
            continue
        if row.get("severity") != \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[
                    row["code"]]:
            findings.append("finding_severity_forged")
        severity_counts[row["severity"]] = \
            severity_counts.get(row["severity"], 0) + 1
    if audit_receipt.get("severity_counts") != \
            severity_counts:
        findings.append("severity_counts_mismatch")
    if audit_receipt.get("clean") is not (not rows):
        findings.append("clean_claim_mismatch")
    if report not in (None, ""):
        try:
            reaudit = audit_hardening_audit_watch_delivery_audit_watch_delivery(
                report, hardening_watch_delivery_audit_watch_receipt,
                policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            findings.append("reaudit_refused")
        else:
            if reaudit["findings"] != rows or reaudit[
                    "report_receipt_sha256"] != \
                    audit_receipt.get(
                        "report_receipt_sha256"):
                findings.append(
                    "reaudit_findings_mismatch")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "valid": not findings, "findings": findings,
        "audit_findings": rows,
        "severity_counts": severity_counts,
        "clean": audit_receipt.get("clean"),
        "audit_receipt_sha256":
            audit_receipt.get("audit_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit "
            "receipt recomputed; ack is not a fix, "
            "fixture is not live and no authority "
            "is minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit-watch successor (stacked on #273).  One PR273
# hardening-watch delivery-audit-watch delivery-audit
# poll compared with caller-owned previous state under
# sealed thresholds: previous receipt hash-verified
# strict (tampered state refused, never compared
# unverified), closed events baseline/no_change/
# new_finding/finding_resolved/finding_growth/
# fixture_as_live/ack_counted_as_fixed/recovered/
# rung_down with fixture/ack alarms every poll, verify
# re-derives events from the sealed spec and snapshots.
# Receipt-only: plain words and endpoint GET are pure
# reads, plan/deliver stay POST-only, prior/now POST-only,
# the watch sends nothing, ack is never fixed, fixture
# is never live, and the receipt hash is unkeyed sha256
# consistency, not authenticity.  Distinct action names:
# the parallel proof chain (#173/#178/#185/#200/#206/
# #218/#223/#238) is untouched.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-"
    "delivery-audit-watch-delivery-audit-watch/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "finding_growth",
    "fixture_as_live", "ack_counted_as_fixed",
    "recovered", "rung_down")
MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL = 80


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_spec(label, severities,
                                finding_growth):
    """Sealed thresholds; strict, never clamped."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(
            label.strip()) > MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_label must be a string "
            f"of <= {MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL} chars")
    _refuse_secret_shaped(label, "hardening_watch_delivery_audit_watch_delivery_audit_watch_label")
    if severities is None or severities == "":
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [p.strip() for p in severities.split(",")
                  if p.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            s not in ALERT_SEVERITIES for s in chosen):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(ALERT_SEVERITIES)}")
    if finding_growth is None or finding_growth == "":
        growth = 1
    elif isinstance(finding_growth, bool) or not isinstance(
            finding_growth, int) or not (
            1 <= finding_growth <= 100_000):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_growth must be "
            "an integer 1..100000, refused, never clamped")
    else:
        growth = finding_growth
    spec = {
        "label": label.strip(),
        "finding_severities": [
            s for s in ALERT_SEVERITIES if s in chosen],
        "finding_growth": growth,
    }
    spec["spec_hash"] = _sha(spec)
    return spec


def _hardening_watch_delivery_audit_watch_delivery_audit_snapshot(receipt):
    by_code = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code"):
            by_code[row["code"]] = by_code.get(
                row["code"], 0) + 1
    return {
        "audit_receipt_sha256":
            receipt.get("audit_receipt_sha256"),
        "report_receipt_sha256":
            receipt.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "chain_head_sha256":
            receipt.get("chain_head_sha256"),
        "clean": receipt.get("clean"),
        "findings_by_code": by_code,
        "severity_counts": dict(
            receipt.get("severity_counts") or {}),
        "outcome_counts": dict(
            receipt.get("outcome_counts") or {}),
        "outcomes_total": receipt.get("outcomes_total"),
        "receipts_total": receipt.get("receipts_total"),
        "prior_receipts": receipt.get("prior_receipts"),
        "partial_delivery": receipt.get("partial_delivery"),
        "envelopes_total": receipt.get("envelopes_total"),
        "rederived_envelopes":
            receipt.get("rederived_envelopes"),
        "fixture_as_live":
            by_code.get("fixture_as_live", 0) > 0,
        "ack_counted_as_fixed":
            by_code.get("ack_counted_as_fixed", 0) > 0,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
    }


def _validate_hardening_watch_delivery_audit_watch_delivery_audit_snapshot(snap):
    if not isinstance(snap, dict):
        return None
    by_code = snap.get("findings_by_code")
    counts = snap.get("severity_counts")
    outcomes = snap.get("outcome_counts")
    if not isinstance(by_code, dict) or not isinstance(
            counts, dict) or not isinstance(outcomes, dict):
        return None
    derived = {}
    for code, n in by_code.items():
        if code not in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
                or isinstance(n, bool) or not isinstance(
                    n, int) or not 0 < n <= 100_000:
            return None
        severity = HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[code]
        derived[severity] = derived.get(severity, 0) + n
    if counts != derived:
        return None
    if snap.get("clean") is not (not by_code):
        return None
    for status, n in outcomes.items():
        if not isinstance(status, str) or isinstance(
                n, bool) or not isinstance(n, int) \
                or not 0 <= n <= 100_000:
            return None
    if snap.get("outcomes_total") != sum(outcomes.values()):
        return None
    for name in ("receipts_total", "prior_receipts"):
        value = snap.get(name)
        if isinstance(value, bool) or not isinstance(
                value, int) or not 0 <= value <= 100_000:
            return None
    if snap["prior_receipts"] > snap["receipts_total"]:
        return None
    if not isinstance(snap.get("partial_delivery"), bool) \
            or not isinstance(
                snap.get("rederived_envelopes"), bool):
        return None
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return None
    if snap.get("ack_counted_as_fixed") is not (
            by_code.get("ack_counted_as_fixed", 0) > 0):
        return None
    if snap.get("ack_is_not_fixed") is not True \
            or snap.get("fixed_claimed") is not False \
            or snap.get("external_send_claimed") is not False:
        return None
    if not isinstance(snap.get("audit_receipt_sha256"), str) \
            or not re.fullmatch(
                r"[0-9a-f]{64}",
                snap["audit_receipt_sha256"]):
        return None
    if isinstance(snap.get("envelopes_total"), bool) \
            or not isinstance(
                snap.get("envelopes_total"), int) \
            or not 0 <= snap["envelopes_total"] <= 100_000:
        return None
    for name in ("report_receipt_sha256",
                 "watch_receipt_sha256",
                 "chain_head_sha256"):
        value = snap.get(name)
        if value is not None and not (
                isinstance(value, str) and re.fullmatch(
                    r"[0-9a-f]{64}", value)):
            return None
    return snap



def _parse_previous_hardening_watch_delivery_audit_watch_delivery_audit_watch(previous):
    previous = _unwrap_hardening_receipt(
        previous, "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch")
    if not isinstance(previous, dict):
        raise ValueError(
            "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch must be an "
            "object or its JSON")
    _refuse_secret_shaped(
        previous, "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch")
    fmt = previous.get("format")
    if fmt == HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        core = {k: v for k, v in previous.items()
                if k != "watch_receipt_sha256"}
        if _sha(core) != previous.get(
                "watch_receipt_sha256"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch receipt "
                "hash mismatch; tampered state refused, "
                "never compared unverified")
        if previous.get("delivery") != \
                "receipt_only_no_external_send" \
                or previous.get("ack_is_not_fixed") is not True \
                or previous.get("fixed_claimed") is not False \
                or previous.get(
                    "external_send_claimed") is not False:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch carries a "
                "forged delivery/ack/fixed claim; refused")
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_snapshot(
            previous.get("snapshot"))
        if snap is None and not previous.get("rung_down"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch snapshot "
                "inconsistent; refused")
        spec = previous.get("spec") or {}
        return {"snapshot": snap,
                "previous_hash":
                    previous["watch_receipt_sha256"],
                "spec_hash": spec.get("spec_hash"),
                "rung_down": bool(previous.get("rung_down"))}
    if fmt == HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        verified = verify_hardening_audit_watch_delivery_audit_watch_delivery_audit(
            previous)
        if not verified.get("valid"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch hardening-"
                "audit receipt does not recompute "
                f"({', '.join(verified['findings'])}); "
                "refused, never compared unverified")
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_watch_delivery_audit_snapshot(previous))
        if snap is None:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch audit "
                "snapshot inconsistent; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["audit_receipt_sha256"],
                "spec_hash": None, "rung_down": False}
    raise ValueError(
        "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch carries no "
        f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
        f"or {HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
        "receipt; refused")


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_events(spec, prev, snap,
                                  rung_reason):
    events = []

    def emit(name, **detail):
        assert name in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({"event": name, **detail})

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_delivery_audit",
             comparison_claimed=False,
             carried_snapshot=prev is not None
             and prev.get("snapshot") is not None)
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"].get(
                 "fixture_as_live", 0),
             note="fixture counted as live in the "
                  "hardening watch delivery audit; alarms every poll, "
                  "fixture is not live")
    if snap["ack_counted_as_fixed"]:
        emit("ack_counted_as_fixed",
             count=snap["findings_by_code"].get(
                 "ack_counted_as_fixed", 0),
             note="ack counted as fixed in the hardening "
                  "audit; alarms every poll, ack is "
                  "never a fix")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["clean"]:
            emit("recovered",
                 note="previous poll rung-down, hardening "
                      "audit clean again; no baseline "
                      "was carried")
        else:
            emit("baseline", clean=snap["clean"],
                 severity_counts=snap["severity_counts"],
                 outcome_counts=snap["outcome_counts"],
                 partial_delivery=snap["partial_delivery"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return events
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    total_was = sum(before["findings_by_code"].values())
    total_now = sum(snap["findings_by_code"].values())
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now_n = snap["findings_by_code"].get(code, 0)
        if now_n > was:
            row = {"code": code,
                   "severity":
                       HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[
                           code],
                   "was": was, "now": now_n}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now_n < was:
            resolved_codes.append(
                {"code": code, "was": was, "now": now_n})
    if new_codes:
        emit("new_finding", findings=new_codes,
             below_severity=below)
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes)
    growth = total_now - total_was
    if growth >= spec["finding_growth"]:
        emit("finding_growth", was=total_was, now=total_now,
             growth=growth,
             threshold=spec["finding_growth"],
             note="hardening-watch-delivery-audit findings grew at/above "
                  "the sealed threshold; ack is not a fix")
    if prev.get("rung_down") and snap["clean"]:
        emit("recovered",
             note="previous poll rung-down, hardening "
                  "audit clean again")
    if not events:
        emit("no_change", clean=snap["clean"],
             severity_counts=snap["severity_counts"],
             outcome_counts=snap["outcome_counts"],
             partial_delivery=snap["partial_delivery"],
             below_severity_new=below,
             note="no gated change; receipt-only, "
                  "nothing sent")
    return events


def watch_hardening_audit_watch_delivery_audit_watch_delivery_audit(
        audit_receipt=None, report=None,
        hardening_watch_delivery_audit_watch_receipt=None, policy=None, *,
        previous=None, label=None, severities=None,
        finding_growth=None, prior_receipts=None,
        prior_delivery=None, now=None, clock=None):
    """Watch one hardening-watch-delivery-audit-watch-delivery-audit poll; receipt-only."""
    spec = _hardening_watch_delivery_audit_watch_delivery_audit_watch_spec(
        label, severities, finding_growth)
    prev = None
    if previous not in (None, ""):
        prev = _parse_previous_hardening_watch_delivery_audit_watch_delivery_audit_watch(previous)
    snap = None
    rung_reason = None
    receipt = None
    if audit_receipt not in (None, ""):
        raw = _unwrap_hardening_receipt(
            audit_receipt, "hardening_watch_delivery_audit_watch_delivery_audit_receipt")
        try:
            verified = verify_hardening_audit_watch_delivery_audit_watch_delivery_audit(
                raw, report=report,
                hardening_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            verified = {"valid": False}
        if not verified.get("valid"):
            rung_reason = "current_delivery_audit_hash_inconsistent"
        else:
            receipt = raw
    elif report not in (None, ""):
        try:
            audit = audit_hardening_audit_watch_delivery_audit_watch_delivery(
                report,
                hardening_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
            receipt = audit["hardening_watch_delivery_audit_watch_delivery_audit_receipt"]
        except ValueError:
            rung_reason = "current_delivery_audit_underivable"
    else:
        rung_reason = "no_current_delivery_audit_supplied"
    if receipt is not None:
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_watch_delivery_audit_snapshot(receipt))
        if snap is None:
            rung_reason = "current_delivery_audit_snapshot_inconsistent"
    events = _hardening_watch_delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    event_names = [e["event"] for e in events]
    carried = snap
    if carried is None and prev is not None:
        carried = prev.get("snapshot")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    core = {
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
        "spec": spec,
        "previous_hash":
            prev["previous_hash"] if prev else None,
        "previous_snapshot":
            prev.get("snapshot") if prev else None,
        "previous_rung_down":
            bool(prev and prev.get("rung_down")),
        "snapshot": carried,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "spec_changed": spec_changed,
        "events": events, "event_names": event_names,
        "delivery": "receipt_only_no_external_send",
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: receipt-only hardening "
                     "watch delivery audit watch; unkeyed sha256 "
                     "consistency only, not authenticity, "
                     "ack is not a fix and fixture is "
                     "not live",
    }
    receipt_out = {**core,
                   "watch_receipt_sha256": _sha(core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt_out,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt": receipt_out,
            "valid": rung_reason is None
            and not (carried or {}).get("fixture_as_live")
            and not (carried or {}).get(
                "ack_counted_as_fixed"),
            "event_vocabulary":
                list(HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
            "plain_summary": (
                "hardening audit watch delivery audit watch delivery audit watch: "
                + ", ".join(event_names)
                + "; receipt-only, ack is not a fix, "
                  "fixture is not live, watch sends "
                  "nothing."),
            "honesty": "comparison over caller-supplied "
                       "hardening-watch-delivery-audit-watch-delivery-audit evidence only; "
                       "a clean watch proves internal "
                       "consistency, not that a sender "
                       "told the truth"}


def verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch(
        watch_receipt):
    """Re-derive a hardening-watch-delivery-audit-watch-delivery-audit-watch receipt."""
    receipt = _unwrap_hardening_receipt(
        watch_receipt, "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt")
    if not isinstance(receipt, dict) or receipt.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        raise ValueError(
            "hardening watch delivery audit watch delivery audit watch delivery audit watch verify needs a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
            "receipt; nothing is trusted without it")
    _refuse_secret_shaped(receipt,
                          "hardening audit watch delivery audit "
                          "watch receipt")
    findings = []
    core = {k: v for k, v in receipt.items() if k not in (
        "watch_receipt_sha256", "ok", "organ",
        "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt", "valid",
        "event_vocabulary", "plain_summary", "honesty")}
    if _sha(core) != receipt.get("watch_receipt_sha256"):
        findings.append("watch_receipt_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _sha(sealed):
        findings.append("spec_seal_mismatch")
    else:
        try:
            resealed = _hardening_watch_delivery_audit_watch_delivery_audit_watch_spec(
                spec.get("label"),
                spec.get("finding_severities"),
                spec.get("finding_growth"))
            if resealed != spec:
                findings.append("spec_outside_vocabulary")
        except ValueError:
            findings.append("spec_outside_vocabulary")
    if receipt.get("delivery") != \
            "receipt_only_no_external_send":
        findings.append("delivery_claim_forged")
    if receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    authority = receipt.get("authority")
    if not isinstance(authority, str) or not authority.startswith(
            "none:"):
        findings.append("forged_authority_claim")
    snap = receipt.get("snapshot")
    if snap is not None and \
            _validate_hardening_watch_delivery_audit_watch_delivery_audit_snapshot(snap) is None:
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and \
            _validate_hardening_watch_delivery_audit_watch_delivery_audit_snapshot(
                prev_snap) is None:
        findings.append("previous_snapshot_inconsistent")
    if not findings:
        prev = None
        if receipt.get("previous_hash") is not None:
            prev = {"snapshot": prev_snap,
                    "previous_hash":
                        receipt["previous_hash"],
                    "spec_hash": None,
                    "rung_down": bool(
                        receipt.get("previous_rung_down"))}
        current = None if receipt.get("rung_down") else snap
        events = _hardening_watch_delivery_audit_watch_delivery_audit_watch_events(
            spec, prev, current, receipt.get("rung_reason"))
        if events != receipt.get("events") or [
                e["event"] for e in events] != receipt.get(
                    "event_names"):
            findings.append("events_do_not_rederive")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "valid": not findings, "findings": findings,
        "event_names": receipt.get("event_names"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves internal "
                     "consistency only, not authenticity "
                     "or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit "
            "watch receipt re-derives: "
            f"valid={not findings}; ack is not a fix, "
            "fixture is not live and no authority is "
            "minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit-watch delivery successor (stacked on #289).
# Hash-verified PR289 hardening-watch delivery-audit-watch
# delivery-audit-watch events (re-derived from the sealed
# spec and snapshots, never trusted; tampered watch
# receipt refused before any encoding) encoded for
# allowlisted channels (masked targets, allowlisted
# envelopes/severity routing), attempted only through an
# injected sender seam: the tool/endpoint surface is
# plan-only named with no sender (named rung-down, no
# external send claimed), strict-bool authorize exactly
# True (plus external_authorized exactly True),
# dedupe/cooldown over caller-owned prior delivery
# without a sender call, bounded retry with
# injected-clock backoff and dead-letter, partial named,
# hash-chained receipts, proof encoded != handed_off !=
# received != acked, no_change quiet.  Plain words plan
# only; plan/deliver are POST-only, verify is a GET pure
# read.  Fixture is never live, ack is never fixed,
# secret-shaped input is refused without echo, verify
# recomputes and refuses forged authority, and the
# receipt hash is unkeyed sha256 consistency, not
# authenticity.  Distinct action names: the parallel
# proof chain is untouched and no existing action
# changes meaning.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-receipt/1")
_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY = {
    "baseline": "low",
    "finding_resolved": "low",
    "recovered": "low",
    "finding_growth": "high",
    "rung_down": "high",
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
}


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt_of(value: Any) -> dict[str, Any]:
    """Hash-verified hardening watch receipt or refusal."""
    _refuse_secret_shaped(
        value, "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt must be "
                "an object or its JSON") from None
    if isinstance(value, dict) and isinstance(
            value.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt"),
            dict):
        value = value["hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt"]
    if not isinstance(value, dict):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt must be a "
            "hardening audit watch delivery audit watch delivery audit watch receipt object")
    verified = (
        verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch(
            value))
    if not verified.get("valid"):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt does not "
            "re-derive ("
            + ", ".join(verified.get("findings") or [])
            + "); delivery refused, never encoded from "
            "unverified hardening-watch-delivery-audit-watch-delivery-audit-watch state")
    return value


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_event_severity(
        event: dict[str, Any]) -> str:
    name = event.get("event")
    if name == "new_finding":
        severities = [row.get("severity") for row in
                      event.get("findings") or []
                      if isinstance(row, dict)]
        for severity in ALERT_SEVERITIES:
            if severity in severities:
                return severity
        return "high"
    return _HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY[name]


def _render_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        kind: str, event: dict, severity: str,
        masked: str) -> Any:
    text = (f"Proof alert delivery hardening audit watch delivery audit watch delivery audit watch "
            f"{event['event']} ({severity}) to {masked}; "
            "ack is not a fix, fixture is not live")
    if kind == "webhook_digest":
        return {"event": event["event"],
                "severity": severity, "text": text,
                "target_masked": masked,
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True}
    if kind == "email":
        return {"subject": "[proof hardening audit watch delivery audit watch delivery audit watch] "
                           f"{event['event']} ({severity})",
                "body": text}
    if kind == "incident_queue":
        return text[:160]
    return text


def _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
        receipts: Any) -> list[dict]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) or len(receipts) > \
            MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "hardening watch delivery audit watch delivery audit watch delivery receipts must be "
            f"a list of at most "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused, "
            "never truncated into a shorter history")
    _refuse_secret_shaped(
        receipts, "hardening watch delivery audit watch delivery audit watch delivery receipts")
    prev = "genesis"
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict) or receipt.get(
                "format") != \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT \
                or receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or receipt.get("status") not in \
                ALERT_DELIVERY_STATUSES \
                or not _is_hash(receipt.get(
                    "envelope_sha256")):
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery chain broken "
                f"at receipt {index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"hardening watch delivery audit watch delivery audit watch delivery receipt "
                f"{index} hash mismatch; tampered "
                "delivery history is refused")
        proof = receipt.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level \
                or receipt.get("ack_is_not_fixed") \
                is not True:
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery receipt "
                f"proof/claim inconsistent at {index}")
        live = receipt.get("status") == \
            "delivered_live" and not receipt.get(
                "fixture")
        if receipt.get("live") is not live:
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery live flag "
                "inconsistent; fixture is never live "
                f"at receipt {index}")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def _prior_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts: Any,
        prior_delivery: Any) -> list[dict]:
    extracted = None
    if prior_delivery not in (None, ""):
        _refuse_secret_shaped(
            prior_delivery, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior")
        value = prior_delivery
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError(
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior must "
                    "be a delivery report, a receipts "
                    "list or their JSON") from None
        if isinstance(value, dict):
            extracted = value.get("receipts")
            if extracted is None and isinstance(
                    value.get("delivery_report"), dict):
                extracted = value["delivery_report"].get(
                    "receipts")
        else:
            extracted = value
        if extracted is None:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior report "
                "carries no receipts; dedupe/cooldown "
                "cannot be derived")
    if prior_receipts is not None and extracted is not None \
            and prior_receipts != extracted:
        raise ValueError(
            "prior receipts and prior delivery disagree; "
            "send one caller-owned history, not two")
    return _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
        extracted if extracted is not None
        else prior_receipts)


def _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None, clock: Any = None,
        include_target: bool = False) -> dict[str, Any]:
    receipt = _hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt_of(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt)
    _refuse_secret_shaped(policy, "delivery policy")
    parsed = _watch_delivery_policy(policy)
    chain = _prior_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts, prior_delivery)
    moment = _watch_delivery_now(clock, now)
    delivered_hashes = {
        r["envelope_sha256"] for r in chain
        if r.get("status") in ("delivered_live",
                               "delivered_fixture")}
    delivered_keys = {
        (r.get("watch_receipt_sha256"), r.get("event"),
         r.get("channel_id"), r.get("target_ref_sha256"))
        for r in chain if r.get("status") in (
            "delivered_live", "delivered_fixture")}
    attempts: dict[str, int] = {}
    last_attempt: dict[str, datetime] = {}
    for row in chain:
        attempts[row["envelope_sha256"]] = attempts.get(
            row["envelope_sha256"], 0) + 1
        if row.get("status") in _WATCH_ATTEMPT_STATUSES:
            key = row.get("cooldown_key") or _cooldown_key(
                row.get("event"), row.get("channel_id"),
                row.get("target_ref_sha256"))
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            if key not in last_attempt or \
                    at > last_attempt[key]:
                last_attempt[key] = at
    min_index = ALERT_SEVERITIES.index(
        parsed["min_severity"])
    envelopes: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for index, event in enumerate(receipt["events"]):
        name = event["event"]
        if name == "no_change":
            decisions.append({
                "event_index": index, "event": name,
                "severity": "low",
                "decision": "quiet_no_change_no_delivery"})
            continue
        severity = _hardening_watch_delivery_audit_watch_delivery_audit_watch_event_severity(event)
        if ALERT_SEVERITIES.index(severity) > min_index:
            decisions.append({
                "event_index": index, "event": name,
                "severity": severity,
                "decision": "below_min_severity"})
            continue
        channel_ids = [c["channel_id"]
                       for c in parsed["channels"].values()
                       if c["enabled"]
                       and severity in c["severities"]]
        decisions.append({
            "event_index": index, "event": name,
            "severity": severity, "decision": "deliver",
            "channel_ids": channel_ids})
        for channel_id in channel_ids:
            channel = parsed["channels"][channel_id]
            masked = _mask_watch_target(
                channel["kind"], channel["target_ref"])
            rendered = _render_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                channel["kind"], event, severity, masked)
            cooldown_key = _cooldown_key(
                name, channel_id,
                channel["target_ref_sha256"])
            envelope_body = {
                "format":
                    HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
                "watch_receipt_sha256":
                    receipt["watch_receipt_sha256"],
                "event_index": index, "event": name,
                "event_sha256": _sha(event),
                "severity": severity,
                "channel_id": channel_id,
                "channel_kind": channel["kind"],
                "renderer": WATCH_DELIVERY_RENDERERS[
                    channel["kind"]],
                "target_masked": masked,
                "target_ref_sha256":
                    channel["target_ref_sha256"],
                "rendered_sha256": _sha(rendered),
                "dedupe_key": _sha({
                    "watch": receipt["watch_receipt_sha256"],
                    "event": name,
                    "channel_id": channel_id,
                    "target": channel["target_ref_sha256"]}),
                "cooldown_key": cooldown_key,
                "fixture": parsed["fixture"],
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True,
            }
            envelope_sha = _sha(envelope_body)
            duplicate = envelope_sha in delivered_hashes \
                or (receipt["watch_receipt_sha256"], name,
                    channel_id,
                    channel["target_ref_sha256"]) \
                in delivered_keys
            cooled_until = None
            if parsed["cooldown_s"] > 0 and not duplicate:
                last = last_attempt.get(cooldown_key)
                if last is not None and (
                        moment - last).total_seconds() \
                        < parsed["cooldown_s"]:
                    cooled_until = (
                        last + timedelta(
                            seconds=parsed["cooldown_s"])
                    ).isoformat()
            envelope = {
                **envelope_body,
                "envelope_sha256": envelope_sha,
                "rendered": rendered,
                "duplicate_of_delivered": duplicate,
                "suppressed_cooldown":
                    cooled_until is not None,
                "cooldown_until": cooled_until,
                "prior_attempts":
                    attempts.get(envelope_sha, 0),
            }
            if include_target:
                envelope["target_ref"] = channel["target_ref"]
            envelopes.append(envelope)
    if len(envelopes) > MAX_ALERT_ENVELOPES:
        raise ValueError(
            f"{len(envelopes)} envelopes exceeds cap "
            f"{MAX_ALERT_ENVELOPES}; refused, never "
            "truncated into a quieter delivery")
    plan: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "watch_receipt_sha256":
            receipt["watch_receipt_sha256"],
        "event_names": list(receipt["event_names"]),
        "delivery": "planned_only_no_external_send",
        "channels": [{
            "channel_id": c["channel_id"],
            "kind": c["kind"],
            "renderer": WATCH_DELIVERY_RENDERERS[c["kind"]],
            "target_masked": _mask_watch_target(
                c["kind"], c["target_ref"]),
            "target_ref_sha256": c["target_ref_sha256"],
            "severities": c["severities"],
            "enabled": c["enabled"]}
            for c in parsed["channels"].values()],
        "min_severity": parsed["min_severity"],
        "policy": {
            "cooldown_s": parsed["cooldown_s"],
            "max_attempts": parsed["max_attempts"],
            "retry_backoff_s": parsed["retry_backoff_s"],
            "fixture": parsed["fixture"]},
        "decisions": decisions, "envelopes": envelopes,
        "envelopes_total": len(envelopes),
        "duplicates": sum(
            1 for e in envelopes
            if e["duplicate_of_delivered"]),
        "suppressed_cooldown": sum(
            1 for e in envelopes
            if e["suppressed_cooldown"]),
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else "genesis"),
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "plain_summary": (
            f"{len(envelopes)} hardening audit watch delivery audit watch delivery audit watch "
            f"delivery envelope(s) planned for events "
            f"{receipt['event_names']}; no_change is "
            "quiet, encoded is not handed_off, received "
            "or acked, ack is never a fix, fixture is "
            "never live, and nothing has been sent."),
        "honesty": "planning sends nothing; delivery "
                   "exists only through an operator-"
                   "injected sender, targets are masked "
                   "outside the sender envelope, fixture "
                   "delivery is never live, and an "
                   "acknowledgement is never a fix",
    }
    plan["plan_receipt_sha256"] = _sha({
        "watch": plan["watch_receipt_sha256"],
        "envelopes": [e["envelope_sha256"]
                      for e in envelopes],
        "decisions": decisions, "policy": plan["policy"],
        "chain_head": plan["chain_head_sha256"]})
    return plan


def plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Plan hardening-watch-delivery-audit-watch-delivery-audit-watch envelopes; sends nothing."""
    return _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock)


def deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        authorized: bool = False,
        external_authorized: bool = False,
        sender: Any = None,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Attempt delivery via the injected sender only.

    Strict-bool authorization gates the sender; no
    sender, a raising sender or an invalid result is a
    named rung-down per envelope, never a claimed send.
    Duplicate and cooldown-suppressed envelopes skip
    the sender.  Failed/nacked/rung-down attempts retry
    up to the policy max_attempts bound with exponential
    nominal backoff from the injected clock (no sleep,
    no scheduler claimed); exhausted failed/nacked
    envelopes dead-letter.  Handed_off and received are
    not acked, only acked acks, and ack is never a fix.
    A fixture policy with a live sender label is refused
    by name.  Every outcome appends a hash-chained
    receipt carrying the masked target only.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    if sender is not None and not callable(sender):
        raise ValueError("sender must be a callable or None")
    plan = _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock, include_target=True)
    bounds = plan["policy"]
    chain = _prior_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts, prior_delivery)
    receipts = list(chain)
    outcomes: list[dict[str, Any]] = []
    retry_plan: list[dict[str, Any]] = []

    def record(envelope, status, detail, attempt=0, *,
               handed_off=False, received=False,
               acked=False, evidence_label=None,
               provider_ref=None, retry_at=None):
        if len(receipts) >= MAX_ALERT_DELIVERY_RECEIPTS:
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery chain would "
                f"exceed cap {MAX_ALERT_DELIVERY_RECEIPTS}; "
                "refused")
        level = ("acked" if acked else
                 "received" if received else
                 "handed_off" if handed_off else "encoded")
        body = {
            "format":
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT,
            "seq": len(receipts) + 1,
            "envelope_sha256": envelope["envelope_sha256"],
            "dedupe_key": envelope["dedupe_key"],
            "cooldown_key": envelope["cooldown_key"],
            "watch_receipt_sha256":
                envelope["watch_receipt_sha256"],
            "event_index": envelope["event_index"],
            "event": envelope["event"],
            "event_sha256": envelope["event_sha256"],
            "severity": envelope["severity"],
            "channel_id": envelope["channel_id"],
            "channel_kind": envelope["channel_kind"],
            "renderer": envelope["renderer"],
            "target_masked": envelope["target_masked"],
            "target_ref_sha256":
                envelope["target_ref_sha256"],
            "rendered_sha256": envelope["rendered_sha256"],
            "status": status, "detail": detail[:500],
            "attempt": attempt, "retry_at": retry_at,
            "evidence_label": evidence_label,
            "fixture": bool(envelope["fixture"]
                            or evidence_label == "fixture"),
            "live": status == "delivered_live"
                    and not envelope["fixture"],
            "proof": {"encoded": True,
                      "handed_off": handed_off,
                      "received": received, "acked": acked,
                      "level": level},
            "ack_is_not_fixed": True,
            "provider_ref": (str(provider_ref)[:256]
                             if provider_ref else None),
            "attempted_at": _watch_delivery_now(
                clock, now).isoformat(),
            "prev_receipt_sha256": (
                receipts[-1]["receipt_sha256"] if receipts
                else "genesis"),
        }
        receipt = {**body, "receipt_sha256": _sha(body)}
        receipts.append(receipt)
        return receipt

    def finish(envelope, receipt):
        outcomes.append({
            "envelope_sha256": envelope["envelope_sha256"],
            "channel_id": envelope["channel_id"],
            "event": envelope["event"],
            "severity": envelope["severity"],
            "target_masked": envelope["target_masked"],
            "status": receipt["status"],
            "detail": receipt["detail"],
            "attempts": receipt["attempt"],
            "proof_level": receipt["proof"]["level"],
            "evidence_label": receipt["evidence_label"],
            "live": receipt["live"],
            "fixture": receipt["fixture"],
            "receipt_sha256": receipt["receipt_sha256"]})

    for envelope in plan["envelopes"]:
        if envelope["duplicate_of_delivered"]:
            finish(envelope, record(
                envelope, "duplicate_skipped",
                "envelope already delivered in the prior "
                "delivery; sender not called again"))
            continue
        if envelope["suppressed_cooldown"]:
            finish(envelope, record(
                envelope, "suppressed_cooldown",
                "cooldown: prior attempt inside "
                f"{bounds['cooldown_s']}s cooldown until "
                f"{envelope['cooldown_until']}; sender "
                "not called"))
            continue
        if authorized is not True:
            finish(envelope, record(
                envelope, "blocked_unauthorized",
                "delivery requires authorized to be "
                "exactly True; sender not called"))
            continue
        if external_authorized is not True:
            finish(envelope, record(
                envelope,
                "blocked_external_authorization_required",
                "external delivery requires "
                "external_authorized to be exactly True; "
                "sender not called"))
            continue
        if sender is None:
            finish(envelope, record(
                envelope, "rung_down_no_sender_injected",
                "no sender injected: delivery rung is "
                "down, nothing was sent and nothing is "
                "claimed sent"))
            continue
        final = None
        for attempt in range(1, bounds["max_attempts"] + 1):
            sender_envelope = {
                k: v for k, v in envelope.items()
                if k not in ("duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
            sender_envelope["attempt"] = attempt
            try:
                result = sender(sender_envelope)
            except Exception as exc:
                status = "rung_down_sender_exception"
                detail = (f"sender raised "
                          f"{type(exc).__name__}; nothing "
                          "is claimed sent")
                label = ("fixture" if bounds["fixture"]
                         else None)
                handed = received = acked = False
                provider_ref = None
            else:
                valid = isinstance(result, dict) \
                    and result.get("status") in (
                        "delivered", "handed_off",
                        "received", "acked", "nacked",
                        "failed") \
                    and result.get("evidence_label") in (
                        "live", "fixture")
                provider_ref = (result.get("provider_ref")
                                if valid else None)
                if valid and provider_ref is not None and (
                        not isinstance(provider_ref, str)
                        or len(provider_ref) > 256):
                    valid = False
                    provider_ref = None
                if valid:
                    try:
                        _refuse_secret_shaped(
                            provider_ref, "provider_ref")
                    except ValueError:
                        valid = False
                        provider_ref = None
                if not valid:
                    status = "rung_down_sender_result_invalid"
                    detail = (
                        "sender result must name status "
                        "delivered|handed_off|received|"
                        "acked|nacked|failed and "
                        "evidence_label live|fixture; "
                        "nothing is claimed sent")
                    label = ("fixture" if bounds["fixture"]
                             else None)
                    handed = received = acked = False
                elif bounds["fixture"] and result[
                        "evidence_label"] == "live":
                    status = "failed"
                    detail = ("fixture_as_live_refused: "
                              "fixture delivery is never "
                              "live; nothing is claimed "
                              "delivered live")
                    label = "fixture"
                    handed = received = acked = False
                    provider_ref = None
                else:
                    label = result["evidence_label"]
                    raw_detail = str(
                        result.get("detail") or "")
                    try:
                        _refuse_secret_shaped(
                            raw_detail, "sender detail")
                    except ValueError:
                        raw_detail = (
                            "detail withheld: secret-shaped")
                    sender_status = result["status"]
                    handed = sender_status in (
                        "handed_off", "received", "acked",
                        "delivered", "nacked")
                    received = sender_status in (
                        "received", "acked", "delivered",
                        "nacked")
                    acked = sender_status == "acked"
                    if sender_status in ("delivered",
                                         "acked"):
                        status = (
                            "delivered_live"
                            if label == "live"
                            else "delivered_fixture")
                    else:
                        status = sender_status
                    detail = raw_detail or (
                        f"sender reported {sender_status}")
                    if label == "fixture" and status == \
                            "delivered_fixture":
                        detail += ("; fixture delivery is "
                                   "not live delivery")
                    if acked:
                        detail += "; ack is not a fix"
            retryable = status in (
                "failed", "nacked",
                "rung_down_sender_exception",
                "rung_down_sender_result_invalid")
            retry_at = None
            if retryable and attempt < bounds["max_attempts"]:
                backoff = bounds["retry_backoff_s"] * (
                    2 ** (attempt - 1))
                retry_at = (_watch_delivery_now(clock, now)
                            + timedelta(seconds=backoff)
                            ).isoformat()
                retry_plan.append({
                    "envelope_sha256":
                        envelope["envelope_sha256"],
                    "channel_id": envelope["channel_id"],
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "backoff_s": backoff,
                    "retry_at": retry_at})
            final = record(
                envelope, status, detail, attempt,
                handed_off=handed, received=received,
                acked=acked, evidence_label=label,
                provider_ref=provider_ref,
                retry_at=retry_at)
            if not retryable:
                break
            if attempt == bounds["max_attempts"] \
                    and bounds["max_attempts"] > 1 \
                    and status in ("failed", "nacked"):
                final = record(
                    envelope, "dead_letter",
                    "bounded attempts exhausted "
                    f"({bounds['max_attempts']}); "
                    "dead-lettered, ack is not fixed and "
                    "nothing is claimed delivered",
                    attempt, handed_off=handed,
                    received=received,
                    evidence_label=label)
        finish(envelope, final)
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
    delivered_live = counts.get("delivered_live", 0)
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    public_envelopes = [{
        k: v for k, v in envelope.items()
        if k != "target_ref"}
        for envelope in plan["envelopes"]]
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": _watch_delivery_now(
            clock, now).isoformat(),
        "watch_receipt_sha256":
            plan["watch_receipt_sha256"],
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "event_names": plan["event_names"],
        "decisions": plan["decisions"],
        "envelopes": public_envelopes,
        "envelopes_total": len(public_envelopes),
        "authorized": authorized,
        "external_authorized": external_authorized,
        "sender_injected": sender is not None,
        "policy": bounds,
        "delivery": (
            "delivered_live_via_injected_sender"
            if delivered_live else
            "no_live_delivery_claimed"),
        "live_deliveries": delivered_live,
        "fixture_deliveries": counts.get(
            "delivered_fixture", 0),
        "partial_delivery": partial,
        "retry_plan": retry_plan,
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "outcome_counts": counts, "outcomes": outcomes,
        "receipts": receipts, "prior_receipts": len(chain),
        "chain_head_sha256": (
            receipts[-1]["receipt_sha256"] if receipts
            else "genesis"),
        "authority": "none: unkeyed hash receipts over "
                     "sender-reported outcomes, not a "
                     "signature and not live-delivery "
                     "proof beyond the sender label",
        "plain_summary": (
            f"hardening audit watch delivery audit watch delivery audit watch delivery: "
            f"{counts or 'no envelopes'} for events "
            f"{plan['event_names']}"
            f"{' partial' if partial else ''}; encoded "
            "is not handed_off, received or acked, ack "
            "is never a fix, fixture is never live."),
        "honesty": "the organ sends nothing itself; live "
                   "delivery is claimed only for a sender "
                   "result labelled live on a non-fixture "
                   "policy, fixture delivery stays "
                   "fixture, blocked/suppressed/rung-down "
                   "envelopes were not sent, and retry "
                   "times are nominal (no sleep, no "
                   "scheduler)",
    }
    report["report_receipt_sha256"] = _sha({
        "plan": report["plan_receipt_sha256"],
        "outcomes": outcomes, "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": report["chain_head_sha256"]})
    return report


def verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        report: Any,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch-delivery-audit-watch-delivery-audit-watch delivery report.

    Forged fixed/external/scheduler/persistence claims,
    ack-as-fixed, fixture-as-live, broken chains, wrong
    counts/partial/proof and envelopes that do not
    re-derive from watch receipt + policy are refused
    by name (ValueError), never rounded to valid.
    """
    _refuse_secret_shaped(
        report, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report must "
                "be an object or its JSON") from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report must be a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; nothing is trusted without it")
    for claim in ("fixed_claimed", "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim) is not False:
            raise ValueError(
                f"forged authority claim {claim}; "
                "delivery mints no such authority")
    if report.get("ack_is_not_fixed") is not True:
        raise ValueError(
            "ack_counted_as_fixed: ack is never a fix")
    authority = report.get("authority")
    if not isinstance(authority, str) or not \
            authority.startswith("none:"):
        raise ValueError("forged authority claim")
    chain = _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
        report.get("receipts"))
    if chain and report.get("chain_head_sha256") != \
            chain[-1]["receipt_sha256"]:
        raise ValueError("chain_head_mismatch")
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        raise ValueError("outcomes_not_a_list")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            raise ValueError(
                "outcome status outside vocabulary")
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("fixture") and outcome.get("live"):
            raise ValueError(
                "fixture_as_live: fixture is never live")
    if report.get("outcome_counts") != counts:
        raise ValueError("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        raise ValueError("partial_delivery_mismatch")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        raise ValueError("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        raise ValueError("fixture_deliveries_mismatch")
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        raise ValueError("envelopes_not_a_list")
    if report.get("envelopes_total") != len(envelopes):
        raise ValueError("envelopes_total_mismatch")
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            raise ValueError("envelope_not_an_object")
        if "target_ref" in envelope:
            raise ValueError(
                "raw_target_in_report: targets stay "
                "masked outside the sender envelope")
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            raise ValueError("envelope_hash_mismatch")
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            raise ValueError("channel_outside_allowlist")
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) or \
                "***" not in masked:
            raise ValueError("masked_target_missing")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        raise ValueError("report_receipt_hash_mismatch")
    rederived = False
    if hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            raise ValueError(
                "re-derive needs both the hardening "
                "audit watch receipt and the policy")
        plan = _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
            prior_receipts=prior_receipts,
            prior_delivery=prior_delivery, now=now,
            clock=clock)
        if [e["envelope_sha256"] for e in
                plan["envelopes"]] != [
                e.get("envelope_sha256")
                for e in envelopes]:
            raise ValueError("envelopes_do_not_rederive")
        if report.get("watch_receipt_sha256") != \
                plan["watch_receipt_sha256"]:
            raise ValueError("watch_receipt_hash_mismatch")
        rederived = True
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "valid": True, "findings": [],
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery report "
            "re-derives; ack is not a fix, fixture is "
            "not live and no authority is minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit-watch delivery audit successor (stacked on #304).
# Read-only audit + verify of the PR304 hardening-watch
# delivery-audit-watch delivery-audit-watch delivery
# report: hash recomputation (report, envelope, rendered,
# chain head), completeness (planned + final receipt +
# outcome per envelope), dedupe/cooldown/retry bounds
# re-derived, expected envelopes re-derived from the
# hash-verified watch + sealed policy when they ride
# along, fixture-as-live / ack-as-fixed /
# no_change-delivered critical in a closed findings
# vocabulary, secret-shaped evidence a finding by code
# only, never echoed.  Plain-word + endpoint GET pure-read
# parity; plan/deliver stay POST-only, prior/now POST-only.
# The audit sends nothing; fixture is never live, ack is
# never fixed, and the receipt hash is unkeyed sha256
# consistency, not authenticity.  Distinct action names:
# the parallel proof chain is untouched.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-"
    "delivery-audit-watch-delivery-"
    "audit-watch-delivery-audit/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = {
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
    "no_change_delivered": "critical",
    "raw_target_in_report": "critical",
    "masked_target_raw_echo": "critical",
    "secret_or_path_present": "critical",
    "forged_authority_claim": "critical",
    "receipt_chain_broken": "critical",
    "duplicate_resent": "critical",
    "report_hash_mismatch": "high",
    "chain_head_mismatch": "high",
    "envelope_hash_mismatch": "high",
    "channel_outside_allowlist": "high",
    "renderer_mismatch": "high",
    "masked_target_mismatch": "high",
    "envelopes_do_not_rederive": "high",
    "rederive_inputs_refused": "high",
    "watch_hash_mismatch": "high",
    "missing_planned_receipt": "high",
    "missing_final_receipt": "high",
    "outcome_without_envelope": "high",
    "receipt_without_envelope": "high",
    "outcome_counts_mismatch": "high",
    "partial_delivery_mismatch": "high",
    "live_deliveries_mismatch": "high",
    "fixture_deliveries_mismatch": "high",
    "retry_bound_exceeded": "high",
    "dead_letter_missing": "high",
    "proof_level_inconsistent": "high",
    "bounds_outside_vocabulary": "high",
    "cooldown_violation": "high",
    "cooldown_suppression_unjustified": "high",
    "attempt_sequence_inconsistent": "medium",
    "suppressed_without_reason": "medium",
    "incomplete_delivery": "medium",
    "partial_delivery": "medium",
    "envelopes_total_mismatch": "medium",
}


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_finding(
        findings: list, code: str, *,
        envelope: Any = None,
        channel: Any = None) -> None:
    findings.append({
        "code": code,
        "severity":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[code],
        "envelope_sha256": envelope if isinstance(
            envelope, str) and re.fullmatch(
                r"[0-9a-f]{64}", envelope) else None,
        "channel_id": channel if isinstance(
            channel, str) and re.fullmatch(
                r"[A-Za-z0-9_.\-]{1,64}", channel)
            else None})


def audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        report: Any,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Audit a hardening-watch delivery-audit-watch
    delivery-audit-watch delivery report read-only.

    Distinct from the parallel delivery-audit chain: this
    audits only the hardening audit-watch delivery
    audit-watch delivery-audit-watch delivery report of the stacked successor.  Hash recomputation (report,
    envelope, rendered, chain head), completeness (every
    envelope carries a planned/first receipt and a final
    receipt matching its outcome; no outcome or new
    receipt without an envelope), dedupe (a delivered
    envelope never re-sent) and cooldown (no sender
    attempt inside the sealed window, suppression only
    when justified) are re-derived.  Fixture-as-live,
    ack-as-fixed and a delivered no_change are critical.
    Findings are a closed vocabulary; secret-shaped
    evidence is a finding by code only, never echoed.
    The audit sends nothing and its receipt is an
    unkeyed consistency hash, not authenticity.
    """
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening watch delivery audit-watch delivery audit-watch delivery audit needs a "
                "delivery report object or its JSON"
            ) from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening watch delivery audit-watch delivery audit-watch delivery audit needs a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; no report is invented")
    findings: list[dict[str, Any]] = []

    def find(code, **kw):
        _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_finding(
            findings, code, **kw)

    try:
        _refuse_secret_shaped(
            report, "hardening watch delivery report")
    except ValueError:
        find("secret_or_path_present")
    if _hardening_raw_target_present(report):
        find("raw_target_in_report")
    for claim in ("signed", "authenticated", "signature",
                  "authority_granted", "fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim):
            find("forged_authority_claim")
    if report.get("ack_is_not_fixed") is not True:
        find("ack_counted_as_fixed")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        find("forged_authority_claim")
    bounds = report.get("policy") \
        if isinstance(report.get("policy"), dict) else {}
    cooldown_s = bounds.get("cooldown_s", 0)
    max_attempts = bounds.get("max_attempts", 1)
    backoff_s = bounds.get("retry_backoff_s", 60)
    fixture_policy = bounds.get("fixture", False)
    bounds_ok = (
        isinstance(cooldown_s, int)
        and not isinstance(cooldown_s, bool)
        and 0 <= cooldown_s <= MAX_WATCH_DELIVERY_COOLDOWN_S
        and isinstance(max_attempts, int)
        and not isinstance(max_attempts, bool)
        and 1 <= max_attempts <= MAX_WATCH_DELIVERY_ATTEMPTS
        and isinstance(backoff_s, int)
        and not isinstance(backoff_s, bool)
        and 0 <= backoff_s <= MAX_WATCH_DELIVERY_BACKOFF_S
        and isinstance(fixture_policy, bool))
    if not bounds_ok:
        find("bounds_outside_vocabulary")
        cooldown_s = cooldown_s if isinstance(
            cooldown_s, int) and not isinstance(
                cooldown_s, bool) and 0 <= cooldown_s \
            <= MAX_WATCH_DELIVERY_COOLDOWN_S else 0
        max_attempts = max_attempts if isinstance(
            max_attempts, int) and not isinstance(
                max_attempts, bool) and 1 <= max_attempts \
            <= MAX_WATCH_DELIVERY_ATTEMPTS \
            else MAX_WATCH_DELIVERY_ATTEMPTS
        fixture_policy = fixture_policy is True
    try:
        chain = _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
            report.get("receipts"))
    except ValueError:
        chain = [row for row in (
            report.get("receipts") or [])
            if isinstance(row, dict)] \
            if isinstance(report.get("receipts"), list) \
            else []
        find("receipt_chain_broken")
    if (chain and report.get("chain_head_sha256") !=
            chain[-1].get("receipt_sha256")) or (
            not chain and report.get(
                "chain_head_sha256") not in (None, "genesis")):
        find("chain_head_mismatch")
    prior_count = report.get("prior_receipts")
    if not isinstance(prior_count, int) \
            or isinstance(prior_count, bool) \
            or not 0 <= prior_count <= len(chain):
        prior_count = 0
        if chain:
            find("receipt_without_envelope")
    new_receipts = chain[prior_count:]
    prior_receipts_rows = chain[:prior_count]
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        envelopes = []
        find("envelopes_total_mismatch")
    if report.get("envelopes_total") != len(envelopes):
        find("envelopes_total_mismatch")
    envelope_hashes: list[Any] = []
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            find("envelope_hash_mismatch")
            continue
        envelope_hashes.append(
            envelope.get("envelope_sha256"))
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            find("envelope_hash_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            find("channel_outside_allowlist",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif envelope.get("renderer") != \
                WATCH_DELIVERY_RENDERERS[
                    envelope["channel_kind"]]:
            find("renderer_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) \
                or "***" not in masked:
            find("masked_target_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif _HARDENING_EMAIL_RE.search(masked) or \
                _HARDENING_EMAIL_RE.search(
                    json.dumps(
                        envelope.get("rendered"),
                        default=str)):
            find("masked_target_raw_echo",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("fixture") and \
                envelope.get("live"):
            find("fixture_as_live",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        outcomes = []
        find("outcome_counts_mismatch")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            find("outcome_counts_mismatch")
            continue
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("envelope_sha256") not in \
                envelope_hashes:
            find("outcome_without_envelope",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("event") == "no_change" and \
                outcome.get("status") in \
                _HARDENING_DELIVERY_AUDIT_DELIVERED:
            find("no_change_delivered",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("fixture") and outcome.get("live"):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("status") == "delivered_live" \
                and (outcome.get("fixture")
                     or fixture_policy):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
    if report.get("outcome_counts") != counts:
        find("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in
                    _HARDENING_DELIVERY_AUDIT_DELIVERED)
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        find("partial_delivery_mismatch")
    elif partial:
        find("partial_delivery")
    if outcomes and not delivered and any(
            o.get("status") in (
                "failed", "nacked", "dead_letter")
            for o in outcomes if isinstance(o, dict)):
        find("incomplete_delivery")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        find("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        find("fixture_deliveries_mismatch")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        find("report_hash_mismatch")
    # Completeness + dedupe/cooldown/retry over receipts.
    by_envelope: dict[Any, list[dict]] = {}
    for row in new_receipts:
        by_envelope.setdefault(
            row.get("envelope_sha256"), []).append(row)
        if row.get("envelope_sha256") not in \
                envelope_hashes:
            find("receipt_without_envelope",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("fixture") and row.get("live"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("status") == "delivered_live" \
                and row.get("fixture"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        proof = row.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level:
            find("proof_level_inconsistent",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
    prior_delivered = {
        row.get("envelope_sha256")
        for row in prior_receipts_rows
        if row.get("status") in (
            "delivered_live", "delivered_fixture")}
    outcome_by_envelope = {
        o.get("envelope_sha256"): o for o in outcomes
        if isinstance(o, dict)}
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            continue
        sha = envelope.get("envelope_sha256")
        rows = by_envelope.get(sha) or []
        if not rows:
            find("missing_planned_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            continue
        outcome = outcome_by_envelope.get(sha)
        if outcome is None or rows[-1].get(
                "receipt_sha256") != outcome.get(
                    "receipt_sha256") or rows[-1].get(
                        "status") != outcome.get("status"):
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        attempts = [row.get("attempt") for row in rows
                    if isinstance(row.get("attempt"), int)
                    and not isinstance(
                        row.get("attempt"), bool)
                    and row.get("attempt", 0) > 0]
        if attempts and max(attempts) > max_attempts:
            find("retry_bound_exceeded",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if attempts != sorted(attempts) or (
                attempts and attempts[0] != 1):
            find("attempt_sequence_inconsistent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        final_status = rows[-1].get("status")
        if final_status in ("failed", "nacked") \
                and max_attempts > 1 and attempts \
                and max(attempts) >= max_attempts:
            find("dead_letter_missing",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if sha in prior_delivered and any(
                row.get("status") in
                _WATCH_ATTEMPT_STATUSES for row in rows):
            find("duplicate_resent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if final_status == "suppressed_cooldown":
            if not envelope.get("suppressed_cooldown") \
                    or not envelope.get("cooldown_until"):
                find("cooldown_suppression_unjustified",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
            if not str(rows[-1].get("detail") or ""):
                find("suppressed_without_reason",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
    if cooldown_s > 0:
        last_attempt: dict[Any, tuple] = {}
        for row in chain:
            if row.get("status") not in \
                    _WATCH_ATTEMPT_STATUSES:
                continue
            key = row.get("cooldown_key")
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            previous = last_attempt.get(key)
            if previous is not None and \
                    previous[1] != row.get(
                        "envelope_sha256") and \
                    0 <= (at - previous[0]
                          ).total_seconds() < cooldown_s \
                    and row in new_receipts:
                find("cooldown_violation",
                     envelope=row.get("envelope_sha256"),
                     channel=row.get("channel_id"))
            last_attempt[key] = (
                at, row.get("envelope_sha256"))
    rederived = False
    if hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            find("rederive_inputs_refused")
        else:
            try:
                plan = _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                    hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
                    prior_receipts=prior_receipts,
                    prior_delivery=prior_delivery,
                    now=now, clock=clock)
                if [e["envelope_sha256"] for e in
                        plan["envelopes"]] != \
                        envelope_hashes:
                    find("envelopes_do_not_rederive")
                if report.get("watch_receipt_sha256") != \
                        plan["watch_receipt_sha256"]:
                    find("watch_hash_mismatch")
                rederived = True
            except ValueError:
                find("rederive_inputs_refused")
    severity_counts: dict[str, int] = {}
    for finding in findings:
        severity_counts[finding["severity"]] = \
            severity_counts.get(finding["severity"], 0) + 1
    audit_core = {
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit",
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            report.get("watch_receipt_sha256"),
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "envelopes_total": len(envelopes),
        "outcomes_total": len(outcomes),
        "receipts_total": len(chain),
        "prior_receipts": prior_count,
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "findings": findings,
        "severity_counts": severity_counts,
        "clean": not findings,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: unkeyed hash audit receipt "
                     "over recomputation, consistency "
                     "only, not authenticity",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit: "
            f"{len(findings)} finding(s) "
            f"{severity_counts or 'clean'}; encoded is "
            "not handed_off, received or acked, ack is "
            "never a fix, fixture is never live, "
            "no_change stays quiet and the audit "
            "sends nothing."),
    }
    receipt = {**audit_core,
               "audit_receipt_sha256": _sha(audit_core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":
                receipt}


def verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        audit_receipt: Any, report: Any = None,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch delivery-audit-watch
    delivery audit receipt.

    Forged authority/ack/fixture claims, findings outside
    the closed vocabulary or with forged severity, and
    counts that do not recompute are findings, never
    rounded to valid.  With the report, the audit is
    re-run and its findings must match exactly.
    """
    if isinstance(audit_receipt, str):
        try:
            audit_receipt = json.loads(audit_receipt)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt "
                "must be an object or its JSON") from None
    if isinstance(audit_receipt, dict) and isinstance(
            audit_receipt.get(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),
            dict):
        audit_receipt = audit_receipt[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
    if not isinstance(audit_receipt, dict) \
            or audit_receipt.get("format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt "
            "must be a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
            "receipt; nothing is trusted without it")
    try:
        _refuse_secret_shaped(
            audit_receipt,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")
    except ValueError:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt "
            "carries secret-shaped evidence; verify "
            "refuses and never echoes it") from None
    findings: list[str] = []
    core = {k: v for k, v in audit_receipt.items()
            if k not in ("audit_receipt_sha256", "ok",
                         "organ",
                         "hardening_watch_delivery_"
                         "audit_receipt")}
    if _sha(core) != audit_receipt.get(
            "audit_receipt_sha256"):
        findings.append("audit_hash_mismatch")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if audit_receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    if audit_receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    authority = audit_receipt.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        findings.append("forged_authority_claim")
    rows = audit_receipt.get("findings")
    if not isinstance(rows, list):
        findings.append("findings_not_a_list")
        rows = []
    severity_counts: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS:
            findings.append("finding_outside_vocabulary")
            continue
        if row.get("severity") != \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[
                    row["code"]]:
            findings.append("finding_severity_forged")
        severity_counts[row["severity"]] = \
            severity_counts.get(row["severity"], 0) + 1
    if audit_receipt.get("severity_counts") != \
            severity_counts:
        findings.append("severity_counts_mismatch")
    if audit_receipt.get("clean") is not (not rows):
        findings.append("clean_claim_mismatch")
    if report not in (None, ""):
        try:
            reaudit = audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                report, hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            findings.append("reaudit_refused")
        else:
            if reaudit["findings"] != rows or reaudit[
                    "report_receipt_sha256"] != \
                    audit_receipt.get(
                        "report_receipt_sha256"):
                findings.append(
                    "reaudit_findings_mismatch")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "valid": not findings, "findings": findings,
        "audit_findings": rows,
        "severity_counts": severity_counts,
        "clean": audit_receipt.get("clean"),
        "audit_receipt_sha256":
            audit_receipt.get("audit_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery audit "
            "receipt recomputed; ack is not a fix, "
            "fixture is not live and no authority "
            "is minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit-watch delivery audit-watch successor (stacked on
# #316).  One PR316 hardening-watch delivery-audit-watch
# delivery-audit-watch delivery-audit poll compared with
# caller-owned previous state under sealed thresholds:
# previous receipt hash-verified strict (tampered state
# refused, never compared unverified), closed events
# baseline/no_change/new_finding/finding_resolved/
# finding_growth/fixture_as_live/ack_counted_as_fixed/
# recovered/rung_down with fixture/ack alarms every poll,
# verify re-derives events from the sealed spec and
# snapshots.  Receipt-only: plain words and endpoint GET
# are pure reads, plan/deliver stay POST-only, prior/now
# POST-only, the watch sends nothing, ack is never fixed,
# fixture is never live, and the receipt hash is unkeyed
# sha256 consistency, not authenticity.  Distinct action
# names: the parallel proof chain is untouched.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-"
    "delivery-audit-watch-delivery-"
    "audit-watch-delivery-audit-watch/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "finding_growth",
    "fixture_as_live", "ack_counted_as_fixed",
    "recovered", "rung_down")
MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL = 80


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_spec(label, severities,
                                finding_growth):
    """Sealed thresholds; strict, never clamped."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(
            label.strip()) > MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label must be a string "
            f"of <= {MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL} chars")
    _refuse_secret_shaped(label, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label")
    if severities is None or severities == "":
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [p.strip() for p in severities.split(",")
                  if p.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            s not in ALERT_SEVERITIES for s in chosen):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(ALERT_SEVERITIES)}")
    if finding_growth is None or finding_growth == "":
        growth = 1
    elif isinstance(finding_growth, bool) or not isinstance(
            finding_growth, int) or not (
            1 <= finding_growth <= 100_000):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth must be "
            "an integer 1..100000, refused, never clamped")
    else:
        growth = finding_growth
    spec = {
        "label": label.strip(),
        "finding_severities": [
            s for s in ALERT_SEVERITIES if s in chosen],
        "finding_growth": growth,
    }
    spec["spec_hash"] = _sha(spec)
    return spec


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(receipt):
    by_code = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code"):
            by_code[row["code"]] = by_code.get(
                row["code"], 0) + 1
    return {
        "audit_receipt_sha256":
            receipt.get("audit_receipt_sha256"),
        "report_receipt_sha256":
            receipt.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "chain_head_sha256":
            receipt.get("chain_head_sha256"),
        "clean": receipt.get("clean"),
        "findings_by_code": by_code,
        "severity_counts": dict(
            receipt.get("severity_counts") or {}),
        "outcome_counts": dict(
            receipt.get("outcome_counts") or {}),
        "outcomes_total": receipt.get("outcomes_total"),
        "receipts_total": receipt.get("receipts_total"),
        "prior_receipts": receipt.get("prior_receipts"),
        "partial_delivery": receipt.get("partial_delivery"),
        "envelopes_total": receipt.get("envelopes_total"),
        "rederived_envelopes":
            receipt.get("rederived_envelopes"),
        "fixture_as_live":
            by_code.get("fixture_as_live", 0) > 0,
        "ack_counted_as_fixed":
            by_code.get("ack_counted_as_fixed", 0) > 0,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
    }


def _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(snap):
    if not isinstance(snap, dict):
        return None
    by_code = snap.get("findings_by_code")
    counts = snap.get("severity_counts")
    outcomes = snap.get("outcome_counts")
    if not isinstance(by_code, dict) or not isinstance(
            counts, dict) or not isinstance(outcomes, dict):
        return None
    derived = {}
    for code, n in by_code.items():
        if code not in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
                or isinstance(n, bool) or not isinstance(
                    n, int) or not 0 < n <= 100_000:
            return None
        severity = HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[code]
        derived[severity] = derived.get(severity, 0) + n
    if counts != derived:
        return None
    if snap.get("clean") is not (not by_code):
        return None
    for status, n in outcomes.items():
        if not isinstance(status, str) or isinstance(
                n, bool) or not isinstance(n, int) \
                or not 0 <= n <= 100_000:
            return None
    if snap.get("outcomes_total") != sum(outcomes.values()):
        return None
    for name in ("receipts_total", "prior_receipts"):
        value = snap.get(name)
        if isinstance(value, bool) or not isinstance(
                value, int) or not 0 <= value <= 100_000:
            return None
    if snap["prior_receipts"] > snap["receipts_total"]:
        return None
    if not isinstance(snap.get("partial_delivery"), bool) \
            or not isinstance(
                snap.get("rederived_envelopes"), bool):
        return None
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return None
    if snap.get("ack_counted_as_fixed") is not (
            by_code.get("ack_counted_as_fixed", 0) > 0):
        return None
    if snap.get("ack_is_not_fixed") is not True \
            or snap.get("fixed_claimed") is not False \
            or snap.get("external_send_claimed") is not False:
        return None
    if not isinstance(snap.get("audit_receipt_sha256"), str) \
            or not re.fullmatch(
                r"[0-9a-f]{64}",
                snap["audit_receipt_sha256"]):
        return None
    if isinstance(snap.get("envelopes_total"), bool) \
            or not isinstance(
                snap.get("envelopes_total"), int) \
            or not 0 <= snap["envelopes_total"] <= 100_000:
        return None
    for name in ("report_receipt_sha256",
                 "watch_receipt_sha256",
                 "chain_head_sha256"):
        value = snap.get(name)
        if value is not None and not (
                isinstance(value, str) and re.fullmatch(
                    r"[0-9a-f]{64}", value)):
            return None
    return snap



def _parse_previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous):
    previous = _unwrap_hardening_receipt(
        previous, "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
    if not isinstance(previous, dict):
        raise ValueError(
            "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch must be an "
            "object or its JSON")
    _refuse_secret_shaped(
        previous, "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
    fmt = previous.get("format")
    if fmt == HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        core = {k: v for k, v in previous.items()
                if k != "watch_receipt_sha256"}
        if _sha(core) != previous.get(
                "watch_receipt_sha256"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch receipt "
                "hash mismatch; tampered state refused, "
                "never compared unverified")
        if previous.get("delivery") != \
                "receipt_only_no_external_send" \
                or previous.get("ack_is_not_fixed") is not True \
                or previous.get("fixed_claimed") is not False \
                or previous.get(
                    "external_send_claimed") is not False:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch carries a "
                "forged delivery/ack/fixed claim; refused")
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
            previous.get("snapshot"))
        if snap is None and not previous.get("rung_down"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch snapshot "
                "inconsistent; refused")
        spec = previous.get("spec") or {}
        return {"snapshot": snap,
                "previous_hash":
                    previous["watch_receipt_sha256"],
                "spec_hash": spec.get("spec_hash"),
                "rung_down": bool(previous.get("rung_down"))}
    if fmt == HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        verified = verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            previous)
        if not verified.get("valid"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch hardening-"
                "audit receipt does not recompute "
                f"({', '.join(verified['findings'])}); "
                "refused, never compared unverified")
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(previous))
        if snap is None:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch audit "
                "snapshot inconsistent; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["audit_receipt_sha256"],
                "spec_hash": None, "rung_down": False}
    raise ValueError(
        "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch carries no "
        f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
        f"or {HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
        "receipt; refused")


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events(spec, prev, snap,
                                  rung_reason):
    events = []

    def emit(name, **detail):
        assert name in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({"event": name, **detail})

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_delivery_audit",
             comparison_claimed=False,
             carried_snapshot=prev is not None
             and prev.get("snapshot") is not None)
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"].get(
                 "fixture_as_live", 0),
             note="fixture counted as live in the "
                  "hardening watch delivery audit; alarms every poll, "
                  "fixture is not live")
    if snap["ack_counted_as_fixed"]:
        emit("ack_counted_as_fixed",
             count=snap["findings_by_code"].get(
                 "ack_counted_as_fixed", 0),
             note="ack counted as fixed in the hardening "
                  "audit; alarms every poll, ack is "
                  "never a fix")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["clean"]:
            emit("recovered",
                 note="previous poll rung-down, hardening "
                      "audit clean again; no baseline "
                      "was carried")
        else:
            emit("baseline", clean=snap["clean"],
                 severity_counts=snap["severity_counts"],
                 outcome_counts=snap["outcome_counts"],
                 partial_delivery=snap["partial_delivery"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return events
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    total_was = sum(before["findings_by_code"].values())
    total_now = sum(snap["findings_by_code"].values())
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now_n = snap["findings_by_code"].get(code, 0)
        if now_n > was:
            row = {"code": code,
                   "severity":
                       HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[
                           code],
                   "was": was, "now": now_n}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now_n < was:
            resolved_codes.append(
                {"code": code, "was": was, "now": now_n})
    if new_codes:
        emit("new_finding", findings=new_codes,
             below_severity=below)
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes)
    growth = total_now - total_was
    if growth >= spec["finding_growth"]:
        emit("finding_growth", was=total_was, now=total_now,
             growth=growth,
             threshold=spec["finding_growth"],
             note="hardening-watch-delivery-audit findings grew at/above "
                  "the sealed threshold; ack is not a fix")
    if prev.get("rung_down") and snap["clean"]:
        emit("recovered",
             note="previous poll rung-down, hardening "
                  "audit clean again")
    if not events:
        emit("no_change", clean=snap["clean"],
             severity_counts=snap["severity_counts"],
             outcome_counts=snap["outcome_counts"],
             partial_delivery=snap["partial_delivery"],
             below_severity_new=below,
             note="no gated change; receipt-only, "
                  "nothing sent")
    return events


def watch_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        audit_receipt=None, report=None,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=None, policy=None, *,
        previous=None, label=None, severities=None,
        finding_growth=None, prior_receipts=None,
        prior_delivery=None, now=None, clock=None):
    """Watch one hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit poll; receipt-only."""
    spec = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
        label, severities, finding_growth)
    prev = None
    if previous not in (None, ""):
        prev = _parse_previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous)
    snap = None
    rung_reason = None
    receipt = None
    if audit_receipt not in (None, ""):
        raw = _unwrap_hardening_receipt(
            audit_receipt, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")
        try:
            verified = verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                raw, report=report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            verified = {"valid": False}
        if not verified.get("valid"):
            rung_reason = "current_delivery_audit_hash_inconsistent"
        else:
            receipt = raw
    elif report not in (None, ""):
        try:
            audit = audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
            receipt = audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
        except ValueError:
            rung_reason = "current_delivery_audit_underivable"
    else:
        rung_reason = "no_current_delivery_audit_supplied"
    if receipt is not None:
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(receipt))
        if snap is None:
            rung_reason = "current_delivery_audit_snapshot_inconsistent"
    events = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    event_names = [e["event"] for e in events]
    carried = snap
    if carried is None and prev is not None:
        carried = prev.get("snapshot")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    core = {
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
        "spec": spec,
        "previous_hash":
            prev["previous_hash"] if prev else None,
        "previous_snapshot":
            prev.get("snapshot") if prev else None,
        "previous_rung_down":
            bool(prev and prev.get("rung_down")),
        "snapshot": carried,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "spec_changed": spec_changed,
        "events": events, "event_names": event_names,
        "delivery": "receipt_only_no_external_send",
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: receipt-only hardening "
                     "watch delivery audit watch; unkeyed sha256 "
                     "consistency only, not authenticity, "
                     "ack is not a fix and fixture is "
                     "not live",
    }
    receipt_out = {**core,
                   "watch_receipt_sha256": _sha(core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt_out,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": receipt_out,
            "valid": rung_reason is None
            and not (carried or {}).get("fixture_as_live")
            and not (carried or {}).get(
                "ack_counted_as_fixed"),
            "event_vocabulary":
                list(HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
            "plain_summary": (
                "hardening audit watch delivery audit watch delivery audit watch delivery audit watch: "
                + ", ".join(event_names)
                + "; receipt-only, ack is not a fix, "
                  "fixture is not live, watch sends "
                  "nothing."),
            "honesty": "comparison over caller-supplied "
                       "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit evidence only; "
                       "a clean watch proves internal "
                       "consistency, not that a sender "
                       "told the truth"}


def verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        watch_receipt):
    """Re-derive a hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt."""
    receipt = _unwrap_hardening_receipt(
        watch_receipt, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")
    if not isinstance(receipt, dict) or receipt.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        raise ValueError(
            "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch verify needs a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
            "receipt; nothing is trusted without it")
    _refuse_secret_shaped(receipt,
                          "hardening audit watch delivery audit "
                          "watch receipt")
    findings = []
    core = {k: v for k, v in receipt.items() if k not in (
        "watch_receipt_sha256", "ok", "organ",
        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt", "valid",
        "event_vocabulary", "plain_summary", "honesty")}
    if _sha(core) != receipt.get("watch_receipt_sha256"):
        findings.append("watch_receipt_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _sha(sealed):
        findings.append("spec_seal_mismatch")
    else:
        try:
            resealed = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
                spec.get("label"),
                spec.get("finding_severities"),
                spec.get("finding_growth"))
            if resealed != spec:
                findings.append("spec_outside_vocabulary")
        except ValueError:
            findings.append("spec_outside_vocabulary")
    if receipt.get("delivery") != \
            "receipt_only_no_external_send":
        findings.append("delivery_claim_forged")
    if receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    authority = receipt.get("authority")
    if not isinstance(authority, str) or not authority.startswith(
            "none:"):
        findings.append("forged_authority_claim")
    snap = receipt.get("snapshot")
    if snap is not None and \
            _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(snap) is None:
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and \
            _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
                prev_snap) is None:
        findings.append("previous_snapshot_inconsistent")
    if not findings:
        prev = None
        if receipt.get("previous_hash") is not None:
            prev = {"snapshot": prev_snap,
                    "previous_hash":
                        receipt["previous_hash"],
                    "spec_hash": None,
                    "rung_down": bool(
                        receipt.get("previous_rung_down"))}
        current = None if receipt.get("rung_down") else snap
        events = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events(
            spec, prev, current, receipt.get("rung_reason"))
        if events != receipt.get("events") or [
                e["event"] for e in events] != receipt.get(
                    "event_names"):
            findings.append("events_do_not_rederive")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "valid": not findings, "findings": findings,
        "event_names": receipt.get("event_names"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves internal "
                     "consistency only, not authenticity "
                     "or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit "
            "watch receipt re-derives: "
            f"valid={not findings}; ack is not a fix, "
            "fixture is not live and no authority is "
            "minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery audit-watch delivery
# audit-watch delivery successor (stacked on #333).
# Hash-verified PR333 hardening-watch delivery-audit-watch delivery-audit-watch
# delivery-audit-watch events (re-derived from the sealed
# spec and snapshots, never trusted; tampered watch
# receipt refused before any encoding) encoded for
# allowlisted channels (masked targets, allowlisted
# envelopes/severity routing), attempted only through an
# injected sender seam: the tool/endpoint surface is
# plan-only named with no sender (named rung-down, no
# external send claimed), strict-bool authorize exactly
# True (plus external_authorized exactly True),
# dedupe/cooldown over caller-owned prior delivery
# without a sender call, bounded retry with
# injected-clock backoff and dead-letter, partial named,
# hash-chained receipts, proof encoded != handed_off !=
# received != acked, no_change quiet.  Plain words plan
# only; plan/deliver are POST-only, verify is a GET pure
# read.  Fixture is never live, ack is never fixed,
# secret-shaped input is refused without echo, verify
# recomputes and refuses forged authority, and the
# receipt hash is unkeyed sha256 consistency, not
# authenticity.  Distinct action names: the parallel
# proof chain is untouched and no existing action
# changes meaning.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-receipt/1")
_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY = {
    "baseline": "low",
    "finding_resolved": "low",
    "recovered": "low",
    "finding_growth": "high",
    "rung_down": "high",
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
}


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_of(value: Any) -> dict[str, Any]:
    """Hash-verified hardening watch receipt or refusal."""
    _refuse_secret_shaped(
        value, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt must be "
                "an object or its JSON") from None
    if isinstance(value, dict) and isinstance(
            value.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"),
            dict):
        value = value["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]
    if not isinstance(value, dict):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt must be a "
            "hardening audit watch delivery audit watch delivery audit watch delivery audit watch receipt object")
    verified = (
        verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            value))
    if not verified.get("valid"):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt does not "
            "re-derive ("
            + ", ".join(verified.get("findings") or [])
            + "); delivery refused, never encoded from "
            "unverified hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch state")
    return value


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_event_severity(
        event: dict[str, Any]) -> str:
    name = event.get("event")
    if name == "new_finding":
        severities = [row.get("severity") for row in
                      event.get("findings") or []
                      if isinstance(row, dict)]
        for severity in ALERT_SEVERITIES:
            if severity in severities:
                return severity
        return "high"
    return _HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY[name]


def _render_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        kind: str, event: dict, severity: str,
        masked: str) -> Any:
    text = (f"Proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch "
            f"{event['event']} ({severity}) to {masked}; "
            "ack is not a fix, fixture is not live")
    if kind == "webhook_digest":
        return {"event": event["event"],
                "severity": severity, "text": text,
                "target_masked": masked,
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True}
    if kind == "email":
        return {"subject": "[proof hardening audit watch delivery audit watch delivery audit watch delivery audit watch] "
                           f"{event['event']} ({severity})",
                "body": text}
    if kind == "incident_queue":
        return text[:160]
    return text


def _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
        receipts: Any) -> list[dict]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) or len(receipts) > \
            MAX_ALERT_DELIVERY_RECEIPTS:
        raise ValueError(
            "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery receipts must be "
            f"a list of at most "
            f"{MAX_ALERT_DELIVERY_RECEIPTS}; refused, "
            "never truncated into a shorter history")
    _refuse_secret_shaped(
        receipts, "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery receipts")
    prev = "genesis"
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict) or receipt.get(
                "format") != \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT \
                or receipt.get("seq") != index + 1 \
                or receipt.get("prev_receipt_sha256") != prev \
                or receipt.get("status") not in \
                ALERT_DELIVERY_STATUSES \
                or not _is_hash(receipt.get(
                    "envelope_sha256")):
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery chain broken "
                f"at receipt {index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _sha(body):
            raise ValueError(
                f"hardening watch delivery audit watch delivery audit watch delivery audit watch delivery receipt "
                f"{index} hash mismatch; tampered "
                "delivery history is refused")
        proof = receipt.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level \
                or receipt.get("ack_is_not_fixed") \
                is not True:
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery receipt "
                f"proof/claim inconsistent at {index}")
        live = receipt.get("status") == \
            "delivered_live" and not receipt.get(
                "fixture")
        if receipt.get("live") is not live:
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery live flag "
                "inconsistent; fixture is never live "
                f"at receipt {index}")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def _prior_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts: Any,
        prior_delivery: Any) -> list[dict]:
    extracted = None
    if prior_delivery not in (None, ""):
        _refuse_secret_shaped(
            prior_delivery, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior")
        value = prior_delivery
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError(
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior must "
                    "be a delivery report, a receipts "
                    "list or their JSON") from None
        if isinstance(value, dict):
            extracted = value.get("receipts")
            if extracted is None and isinstance(
                    value.get("delivery_report"), dict):
                extracted = value["delivery_report"].get(
                    "receipts")
        else:
            extracted = value
        if extracted is None:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior report "
                "carries no receipts; dedupe/cooldown "
                "cannot be derived")
    if prior_receipts is not None and extracted is not None \
            and prior_receipts != extracted:
        raise ValueError(
            "prior receipts and prior delivery disagree; "
            "send one caller-owned history, not two")
    return _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
        extracted if extracted is not None
        else prior_receipts)


def _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None, clock: Any = None,
        include_target: bool = False) -> dict[str, Any]:
    receipt = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_of(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt)
    _refuse_secret_shaped(policy, "delivery policy")
    parsed = _watch_delivery_policy(policy)
    chain = _prior_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts, prior_delivery)
    moment = _watch_delivery_now(clock, now)
    delivered_hashes = {
        r["envelope_sha256"] for r in chain
        if r.get("status") in ("delivered_live",
                               "delivered_fixture")}
    delivered_keys = {
        (r.get("watch_receipt_sha256"), r.get("event"),
         r.get("channel_id"), r.get("target_ref_sha256"))
        for r in chain if r.get("status") in (
            "delivered_live", "delivered_fixture")}
    attempts: dict[str, int] = {}
    last_attempt: dict[str, datetime] = {}
    for row in chain:
        attempts[row["envelope_sha256"]] = attempts.get(
            row["envelope_sha256"], 0) + 1
        if row.get("status") in _WATCH_ATTEMPT_STATUSES:
            key = row.get("cooldown_key") or _cooldown_key(
                row.get("event"), row.get("channel_id"),
                row.get("target_ref_sha256"))
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            if key not in last_attempt or \
                    at > last_attempt[key]:
                last_attempt[key] = at
    min_index = ALERT_SEVERITIES.index(
        parsed["min_severity"])
    envelopes: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for index, event in enumerate(receipt["events"]):
        name = event["event"]
        if name == "no_change":
            decisions.append({
                "event_index": index, "event": name,
                "severity": "low",
                "decision": "quiet_no_change_no_delivery"})
            continue
        severity = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_event_severity(event)
        if ALERT_SEVERITIES.index(severity) > min_index:
            decisions.append({
                "event_index": index, "event": name,
                "severity": severity,
                "decision": "below_min_severity"})
            continue
        channel_ids = [c["channel_id"]
                       for c in parsed["channels"].values()
                       if c["enabled"]
                       and severity in c["severities"]]
        decisions.append({
            "event_index": index, "event": name,
            "severity": severity, "decision": "deliver",
            "channel_ids": channel_ids})
        for channel_id in channel_ids:
            channel = parsed["channels"][channel_id]
            masked = _mask_watch_target(
                channel["kind"], channel["target_ref"])
            rendered = _render_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                channel["kind"], event, severity, masked)
            cooldown_key = _cooldown_key(
                name, channel_id,
                channel["target_ref_sha256"])
            envelope_body = {
                "format":
                    HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
                "watch_receipt_sha256":
                    receipt["watch_receipt_sha256"],
                "event_index": index, "event": name,
                "event_sha256": _sha(event),
                "severity": severity,
                "channel_id": channel_id,
                "channel_kind": channel["kind"],
                "renderer": WATCH_DELIVERY_RENDERERS[
                    channel["kind"]],
                "target_masked": masked,
                "target_ref_sha256":
                    channel["target_ref_sha256"],
                "rendered_sha256": _sha(rendered),
                "dedupe_key": _sha({
                    "watch": receipt["watch_receipt_sha256"],
                    "event": name,
                    "channel_id": channel_id,
                    "target": channel["target_ref_sha256"]}),
                "cooldown_key": cooldown_key,
                "fixture": parsed["fixture"],
                "ack_is_not_fixed": True,
                "fixture_is_not_live": True,
            }
            envelope_sha = _sha(envelope_body)
            duplicate = envelope_sha in delivered_hashes \
                or (receipt["watch_receipt_sha256"], name,
                    channel_id,
                    channel["target_ref_sha256"]) \
                in delivered_keys
            cooled_until = None
            if parsed["cooldown_s"] > 0 and not duplicate:
                last = last_attempt.get(cooldown_key)
                if last is not None and (
                        moment - last).total_seconds() \
                        < parsed["cooldown_s"]:
                    cooled_until = (
                        last + timedelta(
                            seconds=parsed["cooldown_s"])
                    ).isoformat()
            envelope = {
                **envelope_body,
                "envelope_sha256": envelope_sha,
                "rendered": rendered,
                "duplicate_of_delivered": duplicate,
                "suppressed_cooldown":
                    cooled_until is not None,
                "cooldown_until": cooled_until,
                "prior_attempts":
                    attempts.get(envelope_sha, 0),
            }
            if include_target:
                envelope["target_ref"] = channel["target_ref"]
            envelopes.append(envelope)
    if len(envelopes) > MAX_ALERT_ENVELOPES:
        raise ValueError(
            f"{len(envelopes)} envelopes exceeds cap "
            f"{MAX_ALERT_ENVELOPES}; refused, never "
            "truncated into a quieter delivery")
    plan: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": moment.isoformat(),
        "watch_receipt_sha256":
            receipt["watch_receipt_sha256"],
        "event_names": list(receipt["event_names"]),
        "delivery": "planned_only_no_external_send",
        "channels": [{
            "channel_id": c["channel_id"],
            "kind": c["kind"],
            "renderer": WATCH_DELIVERY_RENDERERS[c["kind"]],
            "target_masked": _mask_watch_target(
                c["kind"], c["target_ref"]),
            "target_ref_sha256": c["target_ref_sha256"],
            "severities": c["severities"],
            "enabled": c["enabled"]}
            for c in parsed["channels"].values()],
        "min_severity": parsed["min_severity"],
        "policy": {
            "cooldown_s": parsed["cooldown_s"],
            "max_attempts": parsed["max_attempts"],
            "retry_backoff_s": parsed["retry_backoff_s"],
            "fixture": parsed["fixture"]},
        "decisions": decisions, "envelopes": envelopes,
        "envelopes_total": len(envelopes),
        "duplicates": sum(
            1 for e in envelopes
            if e["duplicate_of_delivered"]),
        "suppressed_cooldown": sum(
            1 for e in envelopes
            if e["suppressed_cooldown"]),
        "prior_receipts": len(chain),
        "chain_head_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else "genesis"),
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "plain_summary": (
            f"{len(envelopes)} hardening audit watch delivery audit watch delivery audit watch delivery audit watch "
            f"delivery envelope(s) planned for events "
            f"{receipt['event_names']}; no_change is "
            "quiet, encoded is not handed_off, received "
            "or acked, ack is never a fix, fixture is "
            "never live, and nothing has been sent."),
        "honesty": "planning sends nothing; delivery "
                   "exists only through an operator-"
                   "injected sender, targets are masked "
                   "outside the sender envelope, fixture "
                   "delivery is never live, and an "
                   "acknowledgement is never a fix",
    }
    plan["plan_receipt_sha256"] = _sha({
        "watch": plan["watch_receipt_sha256"],
        "envelopes": [e["envelope_sha256"]
                      for e in envelopes],
        "decisions": decisions, "policy": plan["policy"],
        "chain_head": plan["chain_head_sha256"]})
    return plan


def plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Plan hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch envelopes; sends nothing."""
    return _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock)


def deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any, policy: Any, *,
        authorized: bool = False,
        external_authorized: bool = False,
        sender: Any = None,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Attempt delivery via the injected sender only.

    Strict-bool authorization gates the sender; no
    sender, a raising sender or an invalid result is a
    named rung-down per envelope, never a claimed send.
    Duplicate and cooldown-suppressed envelopes skip
    the sender.  Failed/nacked/rung-down attempts retry
    up to the policy max_attempts bound with exponential
    nominal backoff from the injected clock (no sleep,
    no scheduler claimed); exhausted failed/nacked
    envelopes dead-letter.  Handed_off and received are
    not acked, only acked acks, and ack is never a fix.
    A fixture policy with a live sender label is refused
    by name.  Every outcome appends a hash-chained
    receipt carrying the masked target only.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    if sender is not None and not callable(sender):
        raise ValueError("sender must be a callable or None")
    plan = _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
        prior_receipts=prior_receipts,
        prior_delivery=prior_delivery, now=now,
        clock=clock, include_target=True)
    bounds = plan["policy"]
    chain = _prior_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts(
        prior_receipts, prior_delivery)
    receipts = list(chain)
    outcomes: list[dict[str, Any]] = []
    retry_plan: list[dict[str, Any]] = []

    def record(envelope, status, detail, attempt=0, *,
               handed_off=False, received=False,
               acked=False, evidence_label=None,
               provider_ref=None, retry_at=None):
        if len(receipts) >= MAX_ALERT_DELIVERY_RECEIPTS:
            raise ValueError(
                "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery chain would "
                f"exceed cap {MAX_ALERT_DELIVERY_RECEIPTS}; "
                "refused")
        level = ("acked" if acked else
                 "received" if received else
                 "handed_off" if handed_off else "encoded")
        body = {
            "format":
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_FORMAT,
            "seq": len(receipts) + 1,
            "envelope_sha256": envelope["envelope_sha256"],
            "dedupe_key": envelope["dedupe_key"],
            "cooldown_key": envelope["cooldown_key"],
            "watch_receipt_sha256":
                envelope["watch_receipt_sha256"],
            "event_index": envelope["event_index"],
            "event": envelope["event"],
            "event_sha256": envelope["event_sha256"],
            "severity": envelope["severity"],
            "channel_id": envelope["channel_id"],
            "channel_kind": envelope["channel_kind"],
            "renderer": envelope["renderer"],
            "target_masked": envelope["target_masked"],
            "target_ref_sha256":
                envelope["target_ref_sha256"],
            "rendered_sha256": envelope["rendered_sha256"],
            "status": status, "detail": detail[:500],
            "attempt": attempt, "retry_at": retry_at,
            "evidence_label": evidence_label,
            "fixture": bool(envelope["fixture"]
                            or evidence_label == "fixture"),
            "live": status == "delivered_live"
                    and not envelope["fixture"],
            "proof": {"encoded": True,
                      "handed_off": handed_off,
                      "received": received, "acked": acked,
                      "level": level},
            "ack_is_not_fixed": True,
            "provider_ref": (str(provider_ref)[:256]
                             if provider_ref else None),
            "attempted_at": _watch_delivery_now(
                clock, now).isoformat(),
            "prev_receipt_sha256": (
                receipts[-1]["receipt_sha256"] if receipts
                else "genesis"),
        }
        receipt = {**body, "receipt_sha256": _sha(body)}
        receipts.append(receipt)
        return receipt

    def finish(envelope, receipt):
        outcomes.append({
            "envelope_sha256": envelope["envelope_sha256"],
            "channel_id": envelope["channel_id"],
            "event": envelope["event"],
            "severity": envelope["severity"],
            "target_masked": envelope["target_masked"],
            "status": receipt["status"],
            "detail": receipt["detail"],
            "attempts": receipt["attempt"],
            "proof_level": receipt["proof"]["level"],
            "evidence_label": receipt["evidence_label"],
            "live": receipt["live"],
            "fixture": receipt["fixture"],
            "receipt_sha256": receipt["receipt_sha256"]})

    for envelope in plan["envelopes"]:
        if envelope["duplicate_of_delivered"]:
            finish(envelope, record(
                envelope, "duplicate_skipped",
                "envelope already delivered in the prior "
                "delivery; sender not called again"))
            continue
        if envelope["suppressed_cooldown"]:
            finish(envelope, record(
                envelope, "suppressed_cooldown",
                "cooldown: prior attempt inside "
                f"{bounds['cooldown_s']}s cooldown until "
                f"{envelope['cooldown_until']}; sender "
                "not called"))
            continue
        if authorized is not True:
            finish(envelope, record(
                envelope, "blocked_unauthorized",
                "delivery requires authorized to be "
                "exactly True; sender not called"))
            continue
        if external_authorized is not True:
            finish(envelope, record(
                envelope,
                "blocked_external_authorization_required",
                "external delivery requires "
                "external_authorized to be exactly True; "
                "sender not called"))
            continue
        if sender is None:
            finish(envelope, record(
                envelope, "rung_down_no_sender_injected",
                "no sender injected: delivery rung is "
                "down, nothing was sent and nothing is "
                "claimed sent"))
            continue
        final = None
        for attempt in range(1, bounds["max_attempts"] + 1):
            sender_envelope = {
                k: v for k, v in envelope.items()
                if k not in ("duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
            sender_envelope["attempt"] = attempt
            try:
                result = sender(sender_envelope)
            except Exception as exc:
                status = "rung_down_sender_exception"
                detail = (f"sender raised "
                          f"{type(exc).__name__}; nothing "
                          "is claimed sent")
                label = ("fixture" if bounds["fixture"]
                         else None)
                handed = received = acked = False
                provider_ref = None
            else:
                valid = isinstance(result, dict) \
                    and result.get("status") in (
                        "delivered", "handed_off",
                        "received", "acked", "nacked",
                        "failed") \
                    and result.get("evidence_label") in (
                        "live", "fixture")
                provider_ref = (result.get("provider_ref")
                                if valid else None)
                if valid and provider_ref is not None and (
                        not isinstance(provider_ref, str)
                        or len(provider_ref) > 256):
                    valid = False
                    provider_ref = None
                if valid:
                    try:
                        _refuse_secret_shaped(
                            provider_ref, "provider_ref")
                    except ValueError:
                        valid = False
                        provider_ref = None
                if not valid:
                    status = "rung_down_sender_result_invalid"
                    detail = (
                        "sender result must name status "
                        "delivered|handed_off|received|"
                        "acked|nacked|failed and "
                        "evidence_label live|fixture; "
                        "nothing is claimed sent")
                    label = ("fixture" if bounds["fixture"]
                             else None)
                    handed = received = acked = False
                elif bounds["fixture"] and result[
                        "evidence_label"] == "live":
                    status = "failed"
                    detail = ("fixture_as_live_refused: "
                              "fixture delivery is never "
                              "live; nothing is claimed "
                              "delivered live")
                    label = "fixture"
                    handed = received = acked = False
                    provider_ref = None
                else:
                    label = result["evidence_label"]
                    raw_detail = str(
                        result.get("detail") or "")
                    try:
                        _refuse_secret_shaped(
                            raw_detail, "sender detail")
                    except ValueError:
                        raw_detail = (
                            "detail withheld: secret-shaped")
                    sender_status = result["status"]
                    handed = sender_status in (
                        "handed_off", "received", "acked",
                        "delivered", "nacked")
                    received = sender_status in (
                        "received", "acked", "delivered",
                        "nacked")
                    acked = sender_status == "acked"
                    if sender_status in ("delivered",
                                         "acked"):
                        status = (
                            "delivered_live"
                            if label == "live"
                            else "delivered_fixture")
                    else:
                        status = sender_status
                    detail = raw_detail or (
                        f"sender reported {sender_status}")
                    if label == "fixture" and status == \
                            "delivered_fixture":
                        detail += ("; fixture delivery is "
                                   "not live delivery")
                    if acked:
                        detail += "; ack is not a fix"
            retryable = status in (
                "failed", "nacked",
                "rung_down_sender_exception",
                "rung_down_sender_result_invalid")
            retry_at = None
            if retryable and attempt < bounds["max_attempts"]:
                backoff = bounds["retry_backoff_s"] * (
                    2 ** (attempt - 1))
                retry_at = (_watch_delivery_now(clock, now)
                            + timedelta(seconds=backoff)
                            ).isoformat()
                retry_plan.append({
                    "envelope_sha256":
                        envelope["envelope_sha256"],
                    "channel_id": envelope["channel_id"],
                    "attempt": attempt,
                    "next_attempt": attempt + 1,
                    "backoff_s": backoff,
                    "retry_at": retry_at})
            final = record(
                envelope, status, detail, attempt,
                handed_off=handed, received=received,
                acked=acked, evidence_label=label,
                provider_ref=provider_ref,
                retry_at=retry_at)
            if not retryable:
                break
            if attempt == bounds["max_attempts"] \
                    and bounds["max_attempts"] > 1 \
                    and status in ("failed", "nacked"):
                final = record(
                    envelope, "dead_letter",
                    "bounded attempts exhausted "
                    f"({bounds['max_attempts']}); "
                    "dead-lettered, ack is not fixed and "
                    "nothing is claimed delivered",
                    attempt, handed_off=handed,
                    received=received,
                    evidence_label=label)
        finish(envelope, final)
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
    delivered_live = counts.get("delivered_live", 0)
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    public_envelopes = [{
        k: v for k, v in envelope.items()
        if k != "target_ref"}
        for envelope in plan["envelopes"]]
    report: dict[str, Any] = {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "checked_at": _watch_delivery_now(
            clock, now).isoformat(),
        "watch_receipt_sha256":
            plan["watch_receipt_sha256"],
        "plan_receipt_sha256": plan["plan_receipt_sha256"],
        "event_names": plan["event_names"],
        "decisions": plan["decisions"],
        "envelopes": public_envelopes,
        "envelopes_total": len(public_envelopes),
        "authorized": authorized,
        "external_authorized": external_authorized,
        "sender_injected": sender is not None,
        "policy": bounds,
        "delivery": (
            "delivered_live_via_injected_sender"
            if delivered_live else
            "no_live_delivery_claimed"),
        "live_deliveries": delivered_live,
        "fixture_deliveries": counts.get(
            "delivered_fixture", 0),
        "partial_delivery": partial,
        "retry_plan": retry_plan,
        "proof_levels": list(WATCH_DELIVERY_PROOF_LEVELS),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "outcome_counts": counts, "outcomes": outcomes,
        "receipts": receipts, "prior_receipts": len(chain),
        "chain_head_sha256": (
            receipts[-1]["receipt_sha256"] if receipts
            else "genesis"),
        "authority": "none: unkeyed hash receipts over "
                     "sender-reported outcomes, not a "
                     "signature and not live-delivery "
                     "proof beyond the sender label",
        "plain_summary": (
            f"hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery: "
            f"{counts or 'no envelopes'} for events "
            f"{plan['event_names']}"
            f"{' partial' if partial else ''}; encoded "
            "is not handed_off, received or acked, ack "
            "is never a fix, fixture is never live."),
        "honesty": "the organ sends nothing itself; live "
                   "delivery is claimed only for a sender "
                   "result labelled live on a non-fixture "
                   "policy, fixture delivery stays "
                   "fixture, blocked/suppressed/rung-down "
                   "envelopes were not sent, and retry "
                   "times are nominal (no sleep, no "
                   "scheduler)",
    }
    report["report_receipt_sha256"] = _sha({
        "plan": report["plan_receipt_sha256"],
        "outcomes": outcomes, "retry_plan": retry_plan,
        "partial_delivery": partial,
        "chain_head": report["chain_head_sha256"]})
    return report


def verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        report: Any,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch delivery report.

    Forged fixed/external/scheduler/persistence claims,
    ack-as-fixed, fixture-as-live, broken chains, wrong
    counts/partial/proof and envelopes that do not
    re-derive from watch receipt + policy are refused
    by name (ValueError), never rounded to valid.
    """
    _refuse_secret_shaped(
        report, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report must "
                "be an object or its JSON") from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report must be a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; nothing is trusted without it")
    for claim in ("fixed_claimed", "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim) is not False:
            raise ValueError(
                f"forged authority claim {claim}; "
                "delivery mints no such authority")
    if report.get("ack_is_not_fixed") is not True:
        raise ValueError(
            "ack_counted_as_fixed: ack is never a fix")
    authority = report.get("authority")
    if not isinstance(authority, str) or not \
            authority.startswith("none:"):
        raise ValueError("forged authority claim")
    chain = _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
        report.get("receipts"))
    if chain and report.get("chain_head_sha256") != \
            chain[-1]["receipt_sha256"]:
        raise ValueError("chain_head_mismatch")
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        raise ValueError("outcomes_not_a_list")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            raise ValueError(
                "outcome status outside vocabulary")
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("fixture") and outcome.get("live"):
            raise ValueError(
                "fixture_as_live: fixture is never live")
    if report.get("outcome_counts") != counts:
        raise ValueError("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in (
        "delivered_live", "delivered_fixture",
        "handed_off", "received"))
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        raise ValueError("partial_delivery_mismatch")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        raise ValueError("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        raise ValueError("fixture_deliveries_mismatch")
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        raise ValueError("envelopes_not_a_list")
    if report.get("envelopes_total") != len(envelopes):
        raise ValueError("envelopes_total_mismatch")
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            raise ValueError("envelope_not_an_object")
        if "target_ref" in envelope:
            raise ValueError(
                "raw_target_in_report: targets stay "
                "masked outside the sender envelope")
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            raise ValueError("envelope_hash_mismatch")
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            raise ValueError("channel_outside_allowlist")
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) or \
                "***" not in masked:
            raise ValueError("masked_target_missing")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        raise ValueError("report_receipt_hash_mismatch")
    rederived = False
    if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            raise ValueError(
                "re-derive needs both the hardening "
                "audit watch receipt and the policy")
        plan = _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
            prior_receipts=prior_receipts,
            prior_delivery=prior_delivery, now=now,
            clock=clock)
        if [e["envelope_sha256"] for e in
                plan["envelopes"]] != [
                e.get("envelope_sha256")
                for e in envelopes]:
            raise ValueError("envelopes_do_not_rederive")
        if report.get("watch_receipt_sha256") != \
                plan["watch_receipt_sha256"]:
            raise ValueError("watch_receipt_hash_mismatch")
        rederived = True
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "valid": True, "findings": [],
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery report "
            "re-derives; ack is not a fix, fixture is "
            "not live and no authority is minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit-watch delivery audit-watch delivery audit successor
# (stacked on #342).  Read-only audit + verify of the PR342
# hardening-watch delivery-audit-watch delivery-audit-watch
# delivery-audit-watch delivery report: hash recomputation
# (report, envelope, rendered, chain head), completeness
# (planned + final receipt + outcome per envelope),
# dedupe/cooldown/retry bounds re-derived, expected
# envelopes re-derived from the hash-verified watch + sealed
# policy when they ride along, fixture-as-live / ack-as-fixed /
# no_change-delivered critical in a closed findings
# vocabulary, secret-shaped evidence a finding by code
# only, never echoed.  Plain-word + endpoint GET pure-read
# parity; plan/deliver stay POST-only, prior/now POST-only.
# The audit sends nothing; fixture is never live, ack is
# never fixed, watch/cleared is never fixed, and the receipt
# hash is unkeyed sha256 consistency, not authenticity.
# Distinct action names: the parallel proof chain is
# untouched.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-"
    "delivery-audit-watch-delivery-"
    "audit-watch-delivery-audit-watch-"
    "delivery-audit/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = {
    "fixture_as_live": "critical",
    "ack_counted_as_fixed": "critical",
    "no_change_delivered": "critical",
    "raw_target_in_report": "critical",
    "masked_target_raw_echo": "critical",
    "secret_or_path_present": "critical",
    "forged_authority_claim": "critical",
    "receipt_chain_broken": "critical",
    "duplicate_resent": "critical",
    "report_hash_mismatch": "high",
    "chain_head_mismatch": "high",
    "envelope_hash_mismatch": "high",
    "channel_outside_allowlist": "high",
    "renderer_mismatch": "high",
    "masked_target_mismatch": "high",
    "envelopes_do_not_rederive": "high",
    "rederive_inputs_refused": "high",
    "watch_hash_mismatch": "high",
    "missing_planned_receipt": "high",
    "missing_final_receipt": "high",
    "outcome_without_envelope": "high",
    "receipt_without_envelope": "high",
    "outcome_counts_mismatch": "high",
    "partial_delivery_mismatch": "high",
    "live_deliveries_mismatch": "high",
    "fixture_deliveries_mismatch": "high",
    "retry_bound_exceeded": "high",
    "dead_letter_missing": "high",
    "proof_level_inconsistent": "high",
    "bounds_outside_vocabulary": "high",
    "cooldown_violation": "high",
    "cooldown_suppression_unjustified": "high",
    "attempt_sequence_inconsistent": "medium",
    "suppressed_without_reason": "medium",
    "incomplete_delivery": "medium",
    "partial_delivery": "medium",
    "envelopes_total_mismatch": "medium",
}


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_finding(
        findings: list, code: str, *,
        envelope: Any = None,
        channel: Any = None) -> None:
    findings.append({
        "code": code,
        "severity":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[code],
        "envelope_sha256": envelope if isinstance(
            envelope, str) and re.fullmatch(
                r"[0-9a-f]{64}", envelope) else None,
        "channel_id": channel if isinstance(
            channel, str) and re.fullmatch(
                r"[A-Za-z0-9_.\-]{1,64}", channel)
            else None})


def audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        report: Any,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Audit a hardening-watch delivery-audit-watch
    delivery-audit-watch delivery-audit-watch delivery report read-only.

    Distinct from the parallel delivery-audit chain: this
    audits only the hardening audit-watch delivery
    audit-watch delivery-audit-watch delivery-audit-watch
    delivery report of the stacked successor.  Hash recomputation (report,
    envelope, rendered, chain head), completeness (every
    envelope carries a planned/first receipt and a final
    receipt matching its outcome; no outcome or new
    receipt without an envelope), dedupe (a delivered
    envelope never re-sent) and cooldown (no sender
    attempt inside the sealed window, suppression only
    when justified) are re-derived.  Fixture-as-live,
    ack-as-fixed and a delivered no_change are critical.
    Findings are a closed vocabulary; secret-shaped
    evidence is a finding by code only, never echoed.
    The audit sends nothing and its receipt is an
    unkeyed consistency hash, not authenticity.
    """
    if isinstance(report, str):
        try:
            report = json.loads(report)
        except ValueError:
            raise ValueError(
                "hardening watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit needs a "
                "delivery report object or its JSON"
            ) from None
    if isinstance(report, dict) and isinstance(
            report.get("delivery_report"), dict):
        report = report["delivery_report"]
    if not isinstance(report, dict) or report.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        raise ValueError(
            "hardening watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit needs a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "report; no report is invented")
    findings: list[dict[str, Any]] = []

    def find(code, **kw):
        _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_finding(
            findings, code, **kw)

    try:
        _refuse_secret_shaped(
            report, "hardening watch delivery report")
    except ValueError:
        find("secret_or_path_present")
    if _hardening_raw_target_present(report):
        find("raw_target_in_report")
    for claim in ("signed", "authenticated", "signature",
                  "authority_granted", "fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if report.get(claim):
            find("forged_authority_claim")
    if report.get("ack_is_not_fixed") is not True:
        find("ack_counted_as_fixed")
    authority = report.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        find("forged_authority_claim")
    bounds = report.get("policy") \
        if isinstance(report.get("policy"), dict) else {}
    cooldown_s = bounds.get("cooldown_s", 0)
    max_attempts = bounds.get("max_attempts", 1)
    backoff_s = bounds.get("retry_backoff_s", 60)
    fixture_policy = bounds.get("fixture", False)
    bounds_ok = (
        isinstance(cooldown_s, int)
        and not isinstance(cooldown_s, bool)
        and 0 <= cooldown_s <= MAX_WATCH_DELIVERY_COOLDOWN_S
        and isinstance(max_attempts, int)
        and not isinstance(max_attempts, bool)
        and 1 <= max_attempts <= MAX_WATCH_DELIVERY_ATTEMPTS
        and isinstance(backoff_s, int)
        and not isinstance(backoff_s, bool)
        and 0 <= backoff_s <= MAX_WATCH_DELIVERY_BACKOFF_S
        and isinstance(fixture_policy, bool))
    if not bounds_ok:
        find("bounds_outside_vocabulary")
        cooldown_s = cooldown_s if isinstance(
            cooldown_s, int) and not isinstance(
                cooldown_s, bool) and 0 <= cooldown_s \
            <= MAX_WATCH_DELIVERY_COOLDOWN_S else 0
        max_attempts = max_attempts if isinstance(
            max_attempts, int) and not isinstance(
                max_attempts, bool) and 1 <= max_attempts \
            <= MAX_WATCH_DELIVERY_ATTEMPTS \
            else MAX_WATCH_DELIVERY_ATTEMPTS
        fixture_policy = fixture_policy is True
    try:
        chain = _verify_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
            report.get("receipts"))
    except ValueError:
        chain = [row for row in (
            report.get("receipts") or [])
            if isinstance(row, dict)] \
            if isinstance(report.get("receipts"), list) \
            else []
        find("receipt_chain_broken")
    if (chain and report.get("chain_head_sha256") !=
            chain[-1].get("receipt_sha256")) or (
            not chain and report.get(
                "chain_head_sha256") not in (None, "genesis")):
        find("chain_head_mismatch")
    prior_count = report.get("prior_receipts")
    if not isinstance(prior_count, int) \
            or isinstance(prior_count, bool) \
            or not 0 <= prior_count <= len(chain):
        prior_count = 0
        if chain:
            find("receipt_without_envelope")
    new_receipts = chain[prior_count:]
    prior_receipts_rows = chain[:prior_count]
    envelopes = report.get("envelopes")
    if not isinstance(envelopes, list):
        envelopes = []
        find("envelopes_total_mismatch")
    if report.get("envelopes_total") != len(envelopes):
        find("envelopes_total_mismatch")
    envelope_hashes: list[Any] = []
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            find("envelope_hash_mismatch")
            continue
        envelope_hashes.append(
            envelope.get("envelope_sha256"))
        body = {k: v for k, v in envelope.items()
                if k not in ("envelope_sha256", "rendered",
                             "duplicate_of_delivered",
                             "suppressed_cooldown",
                             "cooldown_until",
                             "prior_attempts")}
        if envelope.get("envelope_sha256") != _sha(body) \
                or envelope.get("rendered_sha256") != \
                _sha(envelope.get("rendered")):
            find("envelope_hash_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("channel_kind") not in \
                ALERT_CHANNEL_KINDS:
            find("channel_outside_allowlist",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif envelope.get("renderer") != \
                WATCH_DELIVERY_RENDERERS[
                    envelope["channel_kind"]]:
            find("renderer_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        masked = envelope.get("target_masked")
        if not isinstance(masked, str) \
                or "***" not in masked:
            find("masked_target_mismatch",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        elif _HARDENING_EMAIL_RE.search(masked) or \
                _HARDENING_EMAIL_RE.search(
                    json.dumps(
                        envelope.get("rendered"),
                        default=str)):
            find("masked_target_raw_echo",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("fixture") and \
                envelope.get("live"):
            find("fixture_as_live",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
        if envelope.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=envelope.get("envelope_sha256"),
                 channel=envelope.get("channel_id"))
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list):
        outcomes = []
        find("outcome_counts_mismatch")
    counts: dict[str, int] = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get(
                "status") not in ALERT_DELIVERY_STATUSES:
            find("outcome_counts_mismatch")
            continue
        counts[outcome["status"]] = counts.get(
            outcome["status"], 0) + 1
        if outcome.get("envelope_sha256") not in \
                envelope_hashes:
            find("outcome_without_envelope",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("event") == "no_change" and \
                outcome.get("status") in \
                _HARDENING_DELIVERY_AUDIT_DELIVERED:
            find("no_change_delivered",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("fixture") and outcome.get("live"):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
        if outcome.get("status") == "delivered_live" \
                and (outcome.get("fixture")
                     or fixture_policy):
            find("fixture_as_live",
                 envelope=outcome.get("envelope_sha256"),
                 channel=outcome.get("channel_id"))
    if report.get("outcome_counts") != counts:
        find("outcome_counts_mismatch")
    delivered = sum(counts.get(s, 0) for s in
                    _HARDENING_DELIVERY_AUDIT_DELIVERED)
    partial = bool(delivered and delivered < len(outcomes))
    if report.get("partial_delivery") is not partial:
        find("partial_delivery_mismatch")
    elif partial:
        find("partial_delivery")
    if outcomes and not delivered and any(
            o.get("status") in (
                "failed", "nacked", "dead_letter")
            for o in outcomes if isinstance(o, dict)):
        find("incomplete_delivery")
    if report.get("live_deliveries") != counts.get(
            "delivered_live", 0):
        find("live_deliveries_mismatch")
    if report.get("fixture_deliveries") != counts.get(
            "delivered_fixture", 0):
        find("fixture_deliveries_mismatch")
    expected_report_hash = _sha({
        "plan": report.get("plan_receipt_sha256"),
        "outcomes": outcomes,
        "retry_plan": report.get("retry_plan"),
        "partial_delivery": partial,
        "chain_head": report.get("chain_head_sha256")})
    if report.get("report_receipt_sha256") != \
            expected_report_hash:
        find("report_hash_mismatch")
    # Completeness + dedupe/cooldown/retry over receipts.
    by_envelope: dict[Any, list[dict]] = {}
    for row in new_receipts:
        by_envelope.setdefault(
            row.get("envelope_sha256"), []).append(row)
        if row.get("envelope_sha256") not in \
                envelope_hashes:
            find("receipt_without_envelope",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("event") == "no_change":
            find("no_change_delivered",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("fixture") and row.get("live"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("status") == "delivered_live" \
                and row.get("fixture"):
            find("fixture_as_live",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        if row.get("ack_is_not_fixed") is not True:
            find("ack_counted_as_fixed",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
        proof = row.get("proof") or {}
        level = ("acked" if proof.get("acked") else
                 "received" if proof.get("received")
                 else "handed_off"
                 if proof.get("handed_off")
                 else "encoded")
        if proof.get("encoded") is not True \
                or proof.get("level") != level:
            find("proof_level_inconsistent",
                 envelope=row.get("envelope_sha256"),
                 channel=row.get("channel_id"))
    prior_delivered = {
        row.get("envelope_sha256")
        for row in prior_receipts_rows
        if row.get("status") in (
            "delivered_live", "delivered_fixture")}
    outcome_by_envelope = {
        o.get("envelope_sha256"): o for o in outcomes
        if isinstance(o, dict)}
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            continue
        sha = envelope.get("envelope_sha256")
        rows = by_envelope.get(sha) or []
        if not rows:
            find("missing_planned_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
            continue
        outcome = outcome_by_envelope.get(sha)
        if outcome is None or rows[-1].get(
                "receipt_sha256") != outcome.get(
                    "receipt_sha256") or rows[-1].get(
                        "status") != outcome.get("status"):
            find("missing_final_receipt",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        attempts = [row.get("attempt") for row in rows
                    if isinstance(row.get("attempt"), int)
                    and not isinstance(
                        row.get("attempt"), bool)
                    and row.get("attempt", 0) > 0]
        if attempts and max(attempts) > max_attempts:
            find("retry_bound_exceeded",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if attempts != sorted(attempts) or (
                attempts and attempts[0] != 1):
            find("attempt_sequence_inconsistent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        final_status = rows[-1].get("status")
        if final_status in ("failed", "nacked") \
                and max_attempts > 1 and attempts \
                and max(attempts) >= max_attempts:
            find("dead_letter_missing",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if sha in prior_delivered and any(
                row.get("status") in
                _WATCH_ATTEMPT_STATUSES for row in rows):
            find("duplicate_resent",
                 envelope=sha,
                 channel=envelope.get("channel_id"))
        if final_status == "suppressed_cooldown":
            if not envelope.get("suppressed_cooldown") \
                    or not envelope.get("cooldown_until"):
                find("cooldown_suppression_unjustified",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
            if not str(rows[-1].get("detail") or ""):
                find("suppressed_without_reason",
                     envelope=sha,
                     channel=envelope.get("channel_id"))
    if cooldown_s > 0:
        last_attempt: dict[Any, tuple] = {}
        for row in chain:
            if row.get("status") not in \
                    _WATCH_ATTEMPT_STATUSES:
                continue
            key = row.get("cooldown_key")
            try:
                at = _parse_time(row.get("attempted_at"))
            except (ValueError, TypeError):
                continue
            previous = last_attempt.get(key)
            if previous is not None and \
                    previous[1] != row.get(
                        "envelope_sha256") and \
                    0 <= (at - previous[0]
                          ).total_seconds() < cooldown_s \
                    and row in new_receipts:
                find("cooldown_violation",
                     envelope=row.get("envelope_sha256"),
                     channel=row.get("channel_id"))
            last_attempt[key] = (
                at, row.get("envelope_sha256"))
    rederived = False
    if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt not in (None, "") \
            or policy not in (None, ""):
        if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt in (None, "") \
                or policy in (None, ""):
            find("rederive_inputs_refused")
        else:
            try:
                plan = _plan_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                    hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, policy,
                    prior_receipts=prior_receipts,
                    prior_delivery=prior_delivery,
                    now=now, clock=clock)
                if [e["envelope_sha256"] for e in
                        plan["envelopes"]] != \
                        envelope_hashes:
                    find("envelopes_do_not_rederive")
                if report.get("watch_receipt_sha256") != \
                        plan["watch_receipt_sha256"]:
                    find("watch_hash_mismatch")
                rederived = True
            except ValueError:
                find("rederive_inputs_refused")
    severity_counts: dict[str, int] = {}
    for finding in findings:
        severity_counts[finding["severity"]] = \
            severity_counts.get(finding["severity"], 0) + 1
    audit_core = {
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
        "report_receipt_sha256":
            report.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            report.get("watch_receipt_sha256"),
        "chain_head_sha256":
            report.get("chain_head_sha256"),
        "envelopes_total": len(envelopes),
        "outcomes_total": len(outcomes),
        "receipts_total": len(chain),
        "prior_receipts": prior_count,
        "outcome_counts": counts,
        "partial_delivery": partial,
        "rederived_envelopes": rederived,
        "findings": findings,
        "severity_counts": severity_counts,
        "clean": not findings,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: unkeyed hash audit receipt "
                     "over recomputation, consistency "
                     "only, not authenticity",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit: "
            f"{len(findings)} finding(s) "
            f"{severity_counts or 'clean'}; encoded is "
            "not handed_off, received or acked, ack is "
            "never a fix, fixture is never live, "
            "no_change stays quiet and the audit "
            "sends nothing."),
    }
    receipt = {**audit_core,
               "audit_receipt_sha256": _sha(audit_core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":
                receipt}


def verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        audit_receipt: Any, report: Any = None,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        policy: Any = None, *,
        prior_receipts: Any = None,
        prior_delivery: Any = None,
        now: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Recompute a hardening-watch delivery-audit-watch
    delivery-audit-watch delivery audit receipt.

    Forged authority/ack/fixture claims, findings outside
    the closed vocabulary or with forged severity, and
    counts that do not recompute are findings, never
    rounded to valid.  With the report, the audit is
    re-run and its findings must match exactly.
    """
    if isinstance(audit_receipt, str):
        try:
            audit_receipt = json.loads(audit_receipt)
        except ValueError:
            raise ValueError(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt "
                "must be an object or its JSON") from None
    if isinstance(audit_receipt, dict) and isinstance(
            audit_receipt.get(
                "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),
            dict):
        audit_receipt = audit_receipt[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
    if not isinstance(audit_receipt, dict) \
            or audit_receipt.get("format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt "
            "must be a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
            "receipt; nothing is trusted without it")
    try:
        _refuse_secret_shaped(
            audit_receipt,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")
    except ValueError:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt "
            "carries secret-shaped evidence; verify "
            "refuses and never echoes it") from None
    findings: list[str] = []
    core = {k: v for k, v in audit_receipt.items()
            if k not in ("audit_receipt_sha256", "ok",
                         "organ",
                         "hardening_watch_delivery_"
                         "audit_receipt")}
    if _sha(core) != audit_receipt.get(
            "audit_receipt_sha256"):
        findings.append("audit_hash_mismatch")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if audit_receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    if audit_receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    authority = audit_receipt.get("authority")
    if not isinstance(authority, str) \
            or not authority.startswith("none:"):
        findings.append("forged_authority_claim")
    rows = audit_receipt.get("findings")
    if not isinstance(rows, list):
        findings.append("findings_not_a_list")
        rows = []
    severity_counts: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS:
            findings.append("finding_outside_vocabulary")
            continue
        if row.get("severity") != \
                HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[
                    row["code"]]:
            findings.append("finding_severity_forged")
        severity_counts[row["severity"]] = \
            severity_counts.get(row["severity"], 0) + 1
    if audit_receipt.get("severity_counts") != \
            severity_counts:
        findings.append("severity_counts_mismatch")
    if audit_receipt.get("clean") is not (not rows):
        findings.append("clean_claim_mismatch")
    if report not in (None, ""):
        try:
            reaudit = audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                report, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            findings.append("reaudit_refused")
        else:
            if reaudit["findings"] != rows or reaudit[
                    "report_receipt_sha256"] != \
                    audit_receipt.get(
                        "report_receipt_sha256"):
                findings.append(
                    "reaudit_findings_mismatch")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "valid": not findings, "findings": findings,
        "audit_findings": rows,
        "severity_counts": severity_counts,
        "clean": audit_receipt.get("clean"),
        "audit_receipt_sha256":
            audit_receipt.get("audit_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves "
                     "internal consistency only, not "
                     "authenticity or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit watch delivery audit watch delivery audit "
            "receipt recomputed; ack is not a fix, "
            "fixture is not live and no authority "
            "is minted."),
    }


# --- Hardening audit-watch delivery audit-watch delivery
# audit-watch delivery audit-watch delivery audit-watch
# successor (stacked on #366).  One PR366 hardening-watch
# delivery-audit-watch delivery-audit-watch delivery-
# audit-watch delivery-audit poll compared with
# caller-owned previous state under sealed thresholds:
# previous receipt hash-verified strict (tampered state
# refused, never compared unverified), closed events
# baseline/no_change/new_finding/finding_resolved/
# finding_growth/fixture_as_live/ack_counted_as_fixed/
# recovered/rung_down with fixture/ack alarms every poll,
# verify re-derives events from the sealed spec and
# snapshots.  Receipt-only: plain words and endpoint GET
# are pure reads, plan/deliver stay POST-only, prior/now
# POST-only, the watch sends nothing, ack is never fixed,
# fixture is never live, and the receipt hash is unkeyed
# sha256 consistency, not authenticity.  Distinct action
# names: the parallel proof chain is untouched.

HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "proof-alert-delivery-audit-watch-delivery-"
    "hardening-watch-delivery-audit-watch-"
    "delivery-audit-watch-delivery-"
    "audit-watch-delivery-audit-watch-"
    "delivery-audit-watch/1")
HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "finding_growth",
    "fixture_as_live", "ack_counted_as_fixed",
    "recovered", "rung_down")
MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL = 80


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_spec(label, severities,
                                finding_growth):
    """Sealed thresholds; strict, never clamped."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(
            label.strip()) > MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL:
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label must be a string "
            f"of <= {MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL} chars")
    _refuse_secret_shaped(label, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label")
    if severities is None or severities == "":
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [p.strip() for p in severities.split(",")
                  if p.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            s not in ALERT_SEVERITIES for s in chosen):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(ALERT_SEVERITIES)}")
    if finding_growth is None or finding_growth == "":
        growth = 1
    elif isinstance(finding_growth, bool) or not isinstance(
            finding_growth, int) or not (
            1 <= finding_growth <= 100_000):
        raise ValueError(
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth must be "
            "an integer 1..100000, refused, never clamped")
    else:
        growth = finding_growth
    spec = {
        "label": label.strip(),
        "finding_severities": [
            s for s in ALERT_SEVERITIES if s in chosen],
        "finding_growth": growth,
    }
    spec["spec_hash"] = _sha(spec)
    return spec


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(receipt):
    by_code = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code"):
            by_code[row["code"]] = by_code.get(
                row["code"], 0) + 1
    return {
        "audit_receipt_sha256":
            receipt.get("audit_receipt_sha256"),
        "report_receipt_sha256":
            receipt.get("report_receipt_sha256"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "chain_head_sha256":
            receipt.get("chain_head_sha256"),
        "clean": receipt.get("clean"),
        "findings_by_code": by_code,
        "severity_counts": dict(
            receipt.get("severity_counts") or {}),
        "outcome_counts": dict(
            receipt.get("outcome_counts") or {}),
        "outcomes_total": receipt.get("outcomes_total"),
        "receipts_total": receipt.get("receipts_total"),
        "prior_receipts": receipt.get("prior_receipts"),
        "partial_delivery": receipt.get("partial_delivery"),
        "envelopes_total": receipt.get("envelopes_total"),
        "rederived_envelopes":
            receipt.get("rederived_envelopes"),
        "fixture_as_live":
            by_code.get("fixture_as_live", 0) > 0,
        "ack_counted_as_fixed":
            by_code.get("ack_counted_as_fixed", 0) > 0,
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
    }


def _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(snap):
    if not isinstance(snap, dict):
        return None
    by_code = snap.get("findings_by_code")
    counts = snap.get("severity_counts")
    outcomes = snap.get("outcome_counts")
    if not isinstance(by_code, dict) or not isinstance(
            counts, dict) or not isinstance(outcomes, dict):
        return None
    derived = {}
    for code, n in by_code.items():
        if code not in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
                or isinstance(n, bool) or not isinstance(
                    n, int) or not 0 < n <= 100_000:
            return None
        severity = HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[code]
        derived[severity] = derived.get(severity, 0) + n
    if counts != derived:
        return None
    if snap.get("clean") is not (not by_code):
        return None
    for status, n in outcomes.items():
        if not isinstance(status, str) or isinstance(
                n, bool) or not isinstance(n, int) \
                or not 0 <= n <= 100_000:
            return None
    if snap.get("outcomes_total") != sum(outcomes.values()):
        return None
    for name in ("receipts_total", "prior_receipts"):
        value = snap.get(name)
        if isinstance(value, bool) or not isinstance(
                value, int) or not 0 <= value <= 100_000:
            return None
    if snap["prior_receipts"] > snap["receipts_total"]:
        return None
    if not isinstance(snap.get("partial_delivery"), bool) \
            or not isinstance(
                snap.get("rederived_envelopes"), bool):
        return None
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return None
    if snap.get("ack_counted_as_fixed") is not (
            by_code.get("ack_counted_as_fixed", 0) > 0):
        return None
    if snap.get("ack_is_not_fixed") is not True \
            or snap.get("fixed_claimed") is not False \
            or snap.get("external_send_claimed") is not False:
        return None
    if not isinstance(snap.get("audit_receipt_sha256"), str) \
            or not re.fullmatch(
                r"[0-9a-f]{64}",
                snap["audit_receipt_sha256"]):
        return None
    if isinstance(snap.get("envelopes_total"), bool) \
            or not isinstance(
                snap.get("envelopes_total"), int) \
            or not 0 <= snap["envelopes_total"] <= 100_000:
        return None
    for name in ("report_receipt_sha256",
                 "watch_receipt_sha256",
                 "chain_head_sha256"):
        value = snap.get(name)
        if value is not None and not (
                isinstance(value, str) and re.fullmatch(
                    r"[0-9a-f]{64}", value)):
            return None
    return snap



def _parse_previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous):
    previous = _unwrap_hardening_receipt(
        previous, "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
    if not isinstance(previous, dict):
        raise ValueError(
            "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch must be an "
            "object or its JSON")
    _refuse_secret_shaped(
        previous, "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
    fmt = previous.get("format")
    if fmt == HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        core = {k: v for k, v in previous.items()
                if k != "watch_receipt_sha256"}
        if _sha(core) != previous.get(
                "watch_receipt_sha256"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch receipt "
                "hash mismatch; tampered state refused, "
                "never compared unverified")
        if previous.get("delivery") != \
                "receipt_only_no_external_send" \
                or previous.get("ack_is_not_fixed") is not True \
                or previous.get("fixed_claimed") is not False \
                or previous.get(
                    "external_send_claimed") is not False:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch carries a "
                "forged delivery/ack/fixed claim; refused")
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
            previous.get("snapshot"))
        if snap is None and not previous.get("rung_down"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch snapshot "
                "inconsistent; refused")
        spec = previous.get("spec") or {}
        return {"snapshot": snap,
                "previous_hash":
                    previous["watch_receipt_sha256"],
                "spec_hash": spec.get("spec_hash"),
                "rung_down": bool(previous.get("rung_down"))}
    if fmt == HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        verified = verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            previous)
        if not verified.get("valid"):
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch hardening-"
                "audit receipt does not recompute "
                f"({', '.join(verified['findings'])}); "
                "refused, never compared unverified")
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(previous))
        if snap is None:
            raise ValueError(
                "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch audit "
                "snapshot inconsistent; refused")
        return {"snapshot": snap,
                "previous_hash":
                    previous["audit_receipt_sha256"],
                "spec_hash": None, "rung_down": False}
    raise ValueError(
        "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch carries no "
        f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
        f"or {HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} "
        "receipt; refused")


def _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events(spec, prev, snap,
                                  rung_reason):
    events = []

    def emit(name, **detail):
        assert name in HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({"event": name, **detail})

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_delivery_audit",
             comparison_claimed=False,
             carried_snapshot=prev is not None
             and prev.get("snapshot") is not None)
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"].get(
                 "fixture_as_live", 0),
             note="fixture counted as live in the "
                  "hardening watch delivery audit; alarms every poll, "
                  "fixture is not live")
    if snap["ack_counted_as_fixed"]:
        emit("ack_counted_as_fixed",
             count=snap["findings_by_code"].get(
                 "ack_counted_as_fixed", 0),
             note="ack counted as fixed in the hardening "
                  "audit; alarms every poll, ack is "
                  "never a fix")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["clean"]:
            emit("recovered",
                 note="previous poll rung-down, hardening "
                      "audit clean again; no baseline "
                      "was carried")
        else:
            emit("baseline", clean=snap["clean"],
                 severity_counts=snap["severity_counts"],
                 outcome_counts=snap["outcome_counts"],
                 partial_delivery=snap["partial_delivery"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return events
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    total_was = sum(before["findings_by_code"].values())
    total_now = sum(snap["findings_by_code"].values())
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now_n = snap["findings_by_code"].get(code, 0)
        if now_n > was:
            row = {"code": code,
                   "severity":
                       HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS[
                           code],
                   "was": was, "now": now_n}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now_n < was:
            resolved_codes.append(
                {"code": code, "was": was, "now": now_n})
    if new_codes:
        emit("new_finding", findings=new_codes,
             below_severity=below)
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes)
    growth = total_now - total_was
    if growth >= spec["finding_growth"]:
        emit("finding_growth", was=total_was, now=total_now,
             growth=growth,
             threshold=spec["finding_growth"],
             note="hardening-watch-delivery-audit findings grew at/above "
                  "the sealed threshold; ack is not a fix")
    if prev.get("rung_down") and snap["clean"]:
        emit("recovered",
             note="previous poll rung-down, hardening "
                  "audit clean again")
    if not events:
        emit("no_change", clean=snap["clean"],
             severity_counts=snap["severity_counts"],
             outcome_counts=snap["outcome_counts"],
             partial_delivery=snap["partial_delivery"],
             below_severity_new=below,
             note="no gated change; receipt-only, "
                  "nothing sent")
    return events


def watch_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        audit_receipt=None, report=None,
        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=None, policy=None, *,
        previous=None, label=None, severities=None,
        finding_growth=None, prior_receipts=None,
        prior_delivery=None, now=None, clock=None):
    """Watch one hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit poll; receipt-only."""
    spec = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
        label, severities, finding_growth)
    prev = None
    if previous not in (None, ""):
        prev = _parse_previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous)
    snap = None
    rung_reason = None
    receipt = None
    if audit_receipt not in (None, ""):
        raw = _unwrap_hardening_receipt(
            audit_receipt, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")
        try:
            verified = verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                raw, report=report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
        except ValueError:
            verified = {"valid": False}
        if not verified.get("valid"):
            rung_reason = "current_delivery_audit_hash_inconsistent"
        else:
            receipt = raw
    elif report not in (None, ""):
        try:
            audit = audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=policy, prior_receipts=prior_receipts,
                prior_delivery=prior_delivery, now=now,
                clock=clock)
            receipt = audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
        except ValueError:
            rung_reason = "current_delivery_audit_underivable"
    else:
        rung_reason = "no_current_delivery_audit_supplied"
    if receipt is not None:
        snap = _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
            _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(receipt))
        if snap is None:
            rung_reason = "current_delivery_audit_snapshot_inconsistent"
    events = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    event_names = [e["event"] for e in events]
    carried = snap
    if carried is None and prev is not None:
        carried = prev.get("snapshot")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    core = {
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch",
        "spec": spec,
        "previous_hash":
            prev["previous_hash"] if prev else None,
        "previous_snapshot":
            prev.get("snapshot") if prev else None,
        "previous_rung_down":
            bool(prev and prev.get("rung_down")),
        "snapshot": carried,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "spec_changed": spec_changed,
        "events": events, "event_names": event_names,
        "delivery": "receipt_only_no_external_send",
        "ack_is_not_fixed": True,
        "fixed_claimed": False,
        "external_send_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "authority": "none: receipt-only hardening "
                     "watch delivery audit watch delivery "
                     "audit watch; unkeyed sha256 "
                     "consistency only, not authenticity, "
                     "ack is not a fix and fixture is "
                     "not live",
    }
    receipt_out = {**core,
                   "watch_receipt_sha256": _sha(core)}
    return {"ok": True, "organ": "verification_fabric",
            **receipt_out,
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": receipt_out,
            "valid": rung_reason is None
            and not (carried or {}).get("fixture_as_live")
            and not (carried or {}).get(
                "ack_counted_as_fixed"),
            "event_vocabulary":
                list(HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
            "plain_summary": (
                "hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch: "
                + ", ".join(event_names)
                + "; receipt-only, ack is not a fix, "
                  "fixture is not live, watch sends "
                  "nothing."),
            "honesty": "comparison over caller-supplied "
                       "hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit evidence only; "
                       "a clean watch proves internal "
                       "consistency, not that a sender "
                       "told the truth"}


def verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        watch_receipt):
    """Re-derive a hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt."""
    receipt = _unwrap_hardening_receipt(
        watch_receipt, "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")
    if not isinstance(receipt, dict) or receipt.get(
            "format") != \
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        raise ValueError(
            "hardening watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch verify needs a "
            f"{HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
            "receipt; nothing is trusted without it")
    _refuse_secret_shaped(receipt,
                          "hardening audit watch delivery audit "
                          "watch receipt")
    findings = []
    core = {k: v for k, v in receipt.items() if k not in (
        "watch_receipt_sha256", "ok", "organ",
        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt", "valid",
        "event_vocabulary", "plain_summary", "honesty")}
    if _sha(core) != receipt.get("watch_receipt_sha256"):
        findings.append("watch_receipt_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _sha(sealed):
        findings.append("spec_seal_mismatch")
    else:
        try:
            resealed = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
                spec.get("label"),
                spec.get("finding_severities"),
                spec.get("finding_growth"))
            if resealed != spec:
                findings.append("spec_outside_vocabulary")
        except ValueError:
            findings.append("spec_outside_vocabulary")
    if receipt.get("delivery") != \
            "receipt_only_no_external_send":
        findings.append("delivery_claim_forged")
    if receipt.get("ack_is_not_fixed") is not True:
        findings.append("ack_counted_as_fixed")
    for claim in ("fixed_claimed",
                  "external_send_claimed",
                  "scheduler_claimed",
                  "persistence_claimed"):
        if receipt.get(claim) is not False:
            findings.append("forged_authority_claim")
    authority = receipt.get("authority")
    if not isinstance(authority, str) or not authority.startswith(
            "none:"):
        findings.append("forged_authority_claim")
    snap = receipt.get("snapshot")
    if snap is not None and \
            _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(snap) is None:
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and \
            _validate_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_snapshot(
                prev_snap) is None:
        findings.append("previous_snapshot_inconsistent")
    if not findings:
        prev = None
        if receipt.get("previous_hash") is not None:
            prev = {"snapshot": prev_snap,
                    "previous_hash":
                        receipt["previous_hash"],
                    "spec_hash": None,
                    "rung_down": bool(
                        receipt.get("previous_rung_down"))}
        current = None if receipt.get("rung_down") else snap
        events = _hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events(
            spec, prev, current, receipt.get("rung_reason"))
        if events != receipt.get("events") or [
                e["event"] for e in events] != receipt.get(
                    "event_names"):
            findings.append("events_do_not_rederive")
    return {
        "ok": True, "organ": "verification_fabric",
        "action":
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_verify",
        "format":
            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "valid": not findings, "findings": findings,
        "event_names": receipt.get("event_names"),
        "watch_receipt_sha256":
            receipt.get("watch_receipt_sha256"),
        "ack_is_not_fixed": True, "fixed_claimed": False,
        "authority": "none: recomputation proves internal "
                     "consistency only, not authenticity "
                     "or live delivery",
        "plain_summary": (
            "hardening audit watch delivery audit "
            "watch receipt re-derives: "
            f"valid={not findings}; ack is not a fix, "
            "fixture is not live and no authority is "
            "minted."),
    }


def _live_specs() -> dict[str, dict[str, Any]]:
    return resolve_registry(_build_live_registry())["specs"]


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
    if re.match(r"(?:verify |recompute )?watch\b",
                cleaned) and \
            "hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit" in cleaned:  # noqa: E501
        # Delivery-audit watch is receipt-only over
        # caller-owned previous state; plain words never
        # send, schedule or authorize, and plan/deliver
        # stay POST-only.  Distinct from the earlier
        # hardening delivery-audit watch.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?audit\b",
                cleaned) and \
            "hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery" in cleaned:  # noqa: E501
        # Delivery audit is a read over a caller-held
        # report; plain words never send or authorize.
        # Distinct from the parallel delivery-audit chain
        # and from the earlier hardening delivery audit.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit",
                "seed": seed}
    if "hardening audit watch delivery audit watch " \
            "delivery audit watch delivery audit watch" in cleaned and \
            ("deliver" in cleaned
             or "delivery" in cleaned):
        # Hardening-watch delivery-audit-watch delivery-
        # audit-watch delivery plain words plan only;
        # sending needs strict authorization and an
        # injected sender over POST, never plain words.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_"
                    "delivery_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_"
                "delivery_plan",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?watch\b",
                cleaned) and \
            "hardening audit watch delivery audit watch delivery audit watch delivery audit" in cleaned:
        # Delivery-audit watch is receipt-only over
        # caller-owned previous state; plain words never
        # send, schedule or authorize, and plan/deliver
        # stay POST-only.  Distinct from the earlier
        # hardening delivery-audit watch.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?audit\b",
                cleaned) and \
            "hardening audit watch delivery audit watch delivery audit watch delivery" in cleaned:
        # Delivery audit is a read over a caller-held
        # report; plain words never send or authorize.
        # Distinct from the parallel delivery-audit chain
        # and from the earlier hardening delivery audit.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit",
                "seed": seed}
    if "hardening audit watch delivery audit watch " \
            "delivery audit watch" in cleaned and \
            ("deliver" in cleaned
             or "delivery" in cleaned):
        # Hardening-watch delivery-audit-watch delivery-
        # audit-watch delivery plain words plan only;
        # sending needs strict authorization and an
        # injected sender over POST, never plain words.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_plan",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?watch\b",
                cleaned) and \
            "hardening audit watch delivery audit watch delivery audit" in cleaned:
        # Delivery-audit watch is receipt-only over
        # caller-owned previous state; plain words never
        # send, schedule or authorize, and plan/deliver
        # stay POST-only.  Distinct from the earlier
        # hardening delivery-audit watch.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?audit\b",
                cleaned) and \
            "hardening audit watch delivery audit watch delivery" in cleaned:
        # Delivery audit is a read over a caller-held
        # report; plain words never send or authorize.
        # Distinct from the parallel delivery-audit chain
        # and from the earlier hardening delivery audit.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit",
                "seed": seed}
    if "hardening audit watch delivery audit watch" \
            in cleaned and ("deliver" in cleaned
                            or "delivery" in cleaned):
        # Hardening-watch delivery-audit-watch delivery
        # plain words plan only; sending needs strict
        # authorization and an injected sender over POST,
        # never plain words.  Distinct from the parallel
        # proof chain and the earlier hardening delivery.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_plan",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?watch\b",
                cleaned) and \
            "hardening audit watch delivery audit" in cleaned:
        # Delivery-audit watch is receipt-only over
        # caller-owned previous state; plain words never
        # send, schedule or authorize, and plan/deliver
        # stay POST-only.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_watch_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_audit_watch",
                "seed": seed}
    if re.match(r"(?:verify |recompute )?audit\b",
                cleaned) and \
            "hardening audit watch delivery" in cleaned:
        # Delivery audit is a read over a caller-held
        # report; plain words never send or authorize.
        # Distinct from the parallel delivery-audit chain.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_"
                    "audit_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_audit",
                "seed": seed}
    if "hardening audit watch" in cleaned and (
            "watch delivery" in cleaned
            or re.search(r"\bdeliver\b", cleaned)):
        # Hardening-watch delivery plain words plan
        # only; sending needs strict authorization and
        # an injected sender over POST, never plain words.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_delivery_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_plan",
                "seed": seed}
    if "hardening audit watch" in cleaned:
        # Hardening audit-watch is receipt-only over
        # caller-owned previous state; plain words never
        # send, schedule or authorize.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_watch_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch",
                "seed": seed}
    if "hardening" in cleaned and "audit" in cleaned \
            and "watch" in cleaned:
        # Hardening audit is a read over a caller-owned
        # delivery report; plain words never send, and
        # verify/recompute only recomputes the audit receipt.
        # Distinct from the #173/#178 delivery-audit words.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_"
                    "hardening_audit_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit",
                "seed": seed}
    if "alert" in cleaned and "audit" in cleaned \
            and "watch" in cleaned and (
                "watch delivery" in cleaned
                or "watch deliver" in cleaned):
        # Watch delivery plain words plan only; sending
        # needs named authorization and an injected sender
        # over POST, never a stray verb in a sentence.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_delivery_verify",
                    "seed": seed}
        return {"action":
                "alert_delivery_audit_watch_delivery_plan",
                "seed": seed}
    if "alert" in cleaned and "deliver" in cleaned \
            and "audit" in cleaned and "watch" in cleaned:
        # Watch is a receipt-only read over caller-owned
        # previous state; plain words never send or schedule.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action":
                    "alert_delivery_audit_watch_verify",
                    "seed": seed}
        return {"action": "alert_delivery_audit_watch",
                "seed": seed}
    if "alert" in cleaned and "deliver" in cleaned \
            and "audit" in cleaned:
        # Audit is a read over supplied receipts; plain words
        # never send, and verify/recompute only recomputes
        # the audit receipt.
        if "verify" in cleaned or "recompute" in cleaned:
            return {"action": "alert_delivery_audit_verify",
                    "seed": seed}
        fmt = ("markdown" if re.search(r"\b(markdown|md)\b",
                                       cleaned)
               else "html" if "html" in cleaned
               else "ascii" if re.search(
                   r"\b(ascii|text)\b", cleaned)
               else "json")
        return {"action": "alert_delivery_audit",
                "seed": seed, "audit_format": fmt}
    if "alert" in cleaned and "deliver" in cleaned:
        # Plain words plan delivery only; sending needs named
        # authorization and an injected sender over POST, never
        # a stray verb in a sentence.
        return {"action": "alert_delivery_plan", "seed": seed}
    if "alert" in cleaned and ("proof" in cleaned
                               or "trend" in cleaned
                               or "digest" in cleaned):
        # Alerts are a read over snapshots; acknowledging needs
        # a named actor and expiry over POST, never plain words.
        fmt = ("markdown" if re.search(r"\b(markdown|md)\b",
                                       cleaned)
               else "html" if "html" in cleaned
               else "ascii" if re.search(
                   r"\b(ascii|text)\b", cleaned)
               else "json")
        parsed_alerts: dict[str, Any] = {
            "action": "alerts", "seed": seed,
            "alert_format": fmt}
        cap_match = re.search(r"cap\s+(\d+)", cleaned)
        if cap_match:
            parsed_alerts["cap"] = int(cap_match.group(1))
        return parsed_alerts
    if re.search(r"\bdashboard\b", cleaned) \
            or "proof coverage" in cleaned:
        # A dashboard is a read: a stray "run" verb never turns
        # it into execution.
        fmt = ("markdown" if re.search(r"\b(markdown|md)\b",
                                       cleaned)
               else "html" if "html" in cleaned
               else "ascii" if re.search(
                   r"\b(ascii|text)\b", cleaned)
               else "json")
        parsed_dash: dict[str, Any] = {
            "action": "dashboard", "seed": seed,
            "dashboard_format": fmt}
        cap_match = re.search(r"cap\s+(\d+)", cleaned)
        if cap_match:
            parsed_dash["cap"] = int(cap_match.group(1))
        return parsed_dash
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
                "ledger_paydown_plan", "dashboard", "alerts",
                "alert_delivery_plan",
                "alert_delivery_audit",
                "alert_delivery_audit_verify",
                "alert_delivery_audit_watch",
                "alert_delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_"
                "audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_verify")
EXECUTE_ACTIONS = ("run", "fuzz", "sweep_run", "live_sweep_run",
                   "ledger_import", "ledger_paydown_run",
                   "alert_ack", "alert_deliver",
                   "alert_delivery_audit_watch_deliver",
                   "alert_delivery_audit_watch_delivery_"
                   "hardening_audit_watch_deliver",
                   "alert_delivery_audit_watch_delivery_"
                   "hardening_audit_watch_delivery_"
                   "audit_watch_deliver",
                   "alert_delivery_audit_watch_delivery_"
                   "hardening_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "deliver",
                   "alert_delivery_audit_watch_delivery_"
                   "hardening_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver")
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
                "'stale proofs', 'proof coverage dashboard "
                "markdown', 'proof trend alerts "
                "markdown', 'proof alert delivery plan', "
                "'proof alert delivery audit', "
                "'proof alert delivery audit watch', "
                "'proof alert delivery audit watch delivery "
                "plan', "
                "or 'proof status'")
        if normalized not in ("ask", "status") \
                and parsed["action"] != normalized:
            return _err(
                f"action {normalized!r} conflicts with plain "
                f"words resolving to {parsed['action']!r}; "
                "send one or the other")
        resolved = {"ok": True, "action": parsed["action"],
                    "tool": parsed.get("tool", tool),
                    "seed": parsed.get("seed", seed)}
        for key in ("cap", "max_age_s", "offset",
                    "dashboard_format",
                    "alert_format", "audit_format"):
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
        if normalized in (
                "alert_delivery_plan",
                "alert_delivery_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_plan"):
            return {**_err(
                "action 'alert_delivery_plan' carries its "
                "allowlist policy in the body; POST only",
                "method_not_allowed"),
                "http_status": 405}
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
                        dashboard_format: str = "json",
                        sweep_data: Any = None,
                        prior_snapshot: Any = None,
                        snapshots: Any = None,
                        thresholds: Any = None,
                        acknowledgements: Any = None,
                        suppressions: Any = None,
                        tool_ages: Any = None,
                        alert_format: str = "json",
                        alert_dedupe_key: str = "",
                        actor: str = "", reason: str = "",
                        expires_at: str | None = None,
                        delivery_policy: Any = None,
                        delivery_receipts: Any = None,
                        alert_first_seen: Any = None,
                        authorized: bool = False,
                        external_authorized: bool = False,
                        sender: Any = None,
                        delivery_digest: Any = None,
                        delivery_audit: Any = None,
                        audit_cooldown_s: int = 3600,
                        audit_dead_letter_after: int = 3,
                        audit_format: str = "json",
                        previous_audit_watch: Any = None,
                        audit_watch_receipt: Any = None,
                        audit_watch_label: Any = None,
                        audit_watch_ack_rate_floor: Any = None,
                        audit_watch_ack_rate_drop: Any = None,
                        audit_watch_dead_letter_growth:
                            Any = None,
                        audit_watch_finding_severities:
                            Any = None,
                        watch_delivery_receipts: Any = None,
                        watch_delivery_report: Any = None,
                        watch_delivery_prior: Any = None,
                        watch_delivery_now: Any = None,
                        watch_delivery_hardening_audit_receipt:
                            Any = None,
                        previous_hardening_audit_watch:
                            Any = None,
                        hardening_audit_watch_receipt:
                            Any = None,
                        hardening_audit_watch_label:
                            Any = None,
                        hardening_audit_watch_finding_severities:
                            Any = None,
                        hardening_audit_watch_finding_growth:
                            Any = None,
                        hardening_watch_delivery_prior:
                            Any = None,
                        hardening_watch_delivery_now:
                            Any = None,
                        hardening_watch_delivery_report:
                            Any = None,
                        hardening_watch_delivery_audit_receipt:
                            Any = None,
                        previous_hardening_watch_delivery_audit_watch:
                            Any = None,
                        hardening_watch_delivery_audit_watch_receipt:
                            Any = None,
                        hardening_watch_delivery_audit_watch_label:
                            Any = None,
                        hardening_watch_delivery_audit_watch_finding_severities:
                            Any = None,
                        hardening_watch_delivery_audit_watch_finding_growth:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_prior:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_now:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_report:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_receipt:
                            Any = None,
                        previous_hardening_watch_delivery_audit_watch_delivery_audit_watch:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_label:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_growth:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                            Any = None,
                        previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                            Any = None,
                        previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                            Any = None,
                        hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth:
                            Any = None,
                        delivery_clock: Any = None,
                        now: str | None = None) -> dict[str, Any]:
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
        dashboard_format = resolved.get(
            "dashboard_format", dashboard_format)
        alert_format = resolved.get(
            "alert_format", alert_format)
        audit_format = resolved.get(
            "audit_format", audit_format)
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
                        DEFAULT_LIVE_SWEEP_CAP,
                    "max_dashboard_debt": MAX_DASHBOARD_DEBT,
                    "dashboard_formats":
                        list(DASHBOARD_FORMATS),
                    "max_alert_snapshots":
                        MAX_ALERT_SNAPSHOTS,
                    "max_alerts": MAX_ALERTS,
                    "max_alert_acks": MAX_ALERT_ACKS,
                    "alert_rules": list(ALERT_RULES),
                    "alert_threshold_defaults":
                        dict(ALERT_THRESHOLD_DEFAULTS),
                    "alert_channel_kinds":
                        list(ALERT_CHANNEL_KINDS),
                    "max_alert_channels":
                        MAX_ALERT_CHANNELS,
                    "max_alert_escalation_tiers":
                        MAX_ALERT_ESCALATION_TIERS,
                    "alert_delivery_audit_findings":
                        dict(ALERT_DELIVERY_AUDIT_FINDINGS),
                    "max_audit_cooldown_s":
                        MAX_AUDIT_COOLDOWN_S,
                    "alert_delivery_audit_watch_events":
                        list(
                            ALERT_DELIVERY_AUDIT_WATCH_EVENTS),
                    "max_audit_watch_label":
                        MAX_AUDIT_WATCH_LABEL,
                    "alert_delivery_audit_watch_delivery_"
                    "event_severity":
                        dict(_AUDIT_WATCH_EVENT_SEVERITY),
                    "watch_delivery_renderers":
                        dict(WATCH_DELIVERY_RENDERERS),
                    "watch_delivery_proof_levels":
                        list(WATCH_DELIVERY_PROOF_LEVELS),
                    "max_watch_delivery_attempts":
                        MAX_WATCH_DELIVERY_ATTEMPTS,
                    "max_watch_delivery_cooldown_s":
                        MAX_WATCH_DELIVERY_COOLDOWN_S,
                    "watch_delivery_hardening_audit_"
                    "findings": dict(
                        WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS),
                    "hardening_audit_watch_events": list(
                        HARDENING_AUDIT_WATCH_EVENTS),
                    "max_hardening_audit_watch_label":
                        MAX_HARDENING_AUDIT_WATCH_LABEL,
                    "hardening_audit_watch_delivery_"
                    "event_severity": dict(
                        _HARDENING_AUDIT_WATCH_EVENT_SEVERITY),
                    "hardening_audit_watch_delivery_"
                    "proof_levels":
                        list(WATCH_DELIVERY_PROOF_LEVELS),
                    "hardening_audit_watch_delivery_"
                    "audit_findings": dict(
                        HARDENING_WATCH_DELIVERY_AUDIT_FINDINGS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_events": list(
                        HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
                    "max_hardening_watch_delivery_"
                    "audit_watch_label":
                        MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_LABEL,
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_event_severity":
                        dict(
                            _HARDENING_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_proof_levels":
                        list(WATCH_DELIVERY_PROOF_LEVELS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_findings":
                        dict(
                            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_events":
                        list(
                            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
                    "max_hardening_watch_delivery_"
                    "audit_watch_delivery_audit_watch_label":
                        MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL,
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_event_severity":
                        dict(
                            _HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_proof_levels":
                        list(WATCH_DELIVERY_PROOF_LEVELS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_findings":
                        dict(
                            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_events":
                        list(
                            HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
                    "max_hardening_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_label":
                        MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL,
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "event_severity":
                        dict(
                            _HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "proof_levels":
                        list(WATCH_DELIVERY_PROOF_LEVELS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_findings": dict(
                        HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
                    "hardening_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_events":
                        list(HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
                    "max_hardening_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_label": MAX_HARDENING_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL},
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
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch":
            return watch_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
                report=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=delivery_policy,
                previous=previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
                label=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label,
                severities=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities,
                finding_growth=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth,
                prior_delivery=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_verify":  # noqa: E501
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery audit watch delivery "
                    "audit watch verify needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt to "
                    "re-derive; nothing is trusted "
                    "without it")
            return verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery audit watch delivery audit "
                    "needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "report to recompute; "
                    "no report is invented and nothing "
                    "is sent")
            return audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery audit watch delivery audit "
                    "verify needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_receipt to "
                    "recompute; nothing is trusted "
                    "without it")
            return verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action in (
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver"):
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery needs a hash-verified "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt; "
                    "no event is invented and nothing "
                    "is sent")
            if delivery_policy is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery needs an explicit "
                    "allowlist delivery_policy; no "
                    "channel is invented and nothing "
                    "is sent")
            if action.endswith("_plan"):
                return plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                    hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                    delivery_policy,
                    prior_delivery=
                    hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                    now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                    or hardening_watch_delivery_audit_watch_delivery_now
                    or hardening_watch_delivery_now
                    or watch_delivery_now or now,
                    clock=delivery_clock)
            # No sender is injected on the tool/endpoint
            # surface, so surface deliver is a named
            # rung-down per envelope; no external send
            # is claimed.
            return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                delivery_policy,
                authorized=authorized,
                external_authorized=external_authorized,
                sender=sender,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery verify needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_report to recompute; "
                    "nothing is trusted without it")
            return verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch":
            return watch_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
                report=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=delivery_policy,
                previous=
                previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
                label=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label,
                severities=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities,
                finding_growth=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery audit watch verify needs "
                    "the hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt to "
                    "re-derive; nothing is trusted "
                    "without it")
            return verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery audit needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_report to recompute; "
                    "no report is invented and nothing "
                    "is sent")
            return audit_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery audit verify needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_receipt to "
                    "recompute; nothing is trusted "
                    "without it")
            return verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action in (
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "deliver"):
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery needs a hash-verified "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt; "
                    "no event is invented and nothing "
                    "is sent")
            if delivery_policy is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery needs an explicit "
                    "allowlist delivery_policy; no "
                    "channel is invented and nothing "
                    "is sent")
            if action.endswith("_plan"):
                return plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                    hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                    delivery_policy,
                    prior_delivery=
                    hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                    now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                    or hardening_watch_delivery_audit_watch_delivery_now
                    or hardening_watch_delivery_now
                    or watch_delivery_now or now,
                    clock=delivery_clock)
            # No sender is injected on the tool/endpoint
            # surface, so surface deliver is a named
            # rung-down per envelope; no external send
            # is claimed.
            return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                delivery_policy,
                authorized=authorized,
                external_authorized=external_authorized,
                sender=sender,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "delivery verify needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_report to recompute; "
                    "nothing is trusted without it")
            return verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt,
                policy=delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action in (
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_deliver"):
            if hardening_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery needs a "
                    "hash-verified hardening_watch_"
                    "delivery_audit_watch_receipt; no "
                    "event is invented and nothing is "
                    "sent")
            if delivery_policy is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery needs an "
                    "explicit allowlist delivery_policy; "
                    "no channel is invented and nothing "
                    "is sent")
            if action.endswith("_plan"):
                return plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery(
                    hardening_watch_delivery_audit_watch_receipt,
                    delivery_policy,
                    prior_delivery=
                    hardening_watch_delivery_audit_watch_delivery_prior,
                    now=hardening_watch_delivery_audit_watch_delivery_now
                    or hardening_watch_delivery_now
                    or watch_delivery_now or now,
                    clock=delivery_clock)
            # No sender is injected on the tool/endpoint
            # surface, so surface deliver is a named
            # rung-down per envelope; no external send
            # is claimed.
            return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch(
                hardening_watch_delivery_audit_watch_receipt,
                delivery_policy,
                authorized=authorized,
                external_authorized=external_authorized,
                sender=sender,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_verify":
            if hardening_watch_delivery_audit_watch_delivery_report \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery verify needs "
                    "the hardening_watch_delivery_audit_"
                    "watch_delivery_report to recompute; "
                    "nothing is trusted without it")
            return verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery(
                hardening_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_receipt=
                hardening_watch_delivery_audit_watch_receipt,
                policy=delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit":
            if hardening_watch_delivery_audit_watch_delivery_report \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit needs the "
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_report to recompute; "
                    "no report is invented and nothing "
                    "is sent")
            return audit_hardening_audit_watch_delivery_audit_watch_delivery(
                hardening_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit verify "
                    "needs the hardening_watch_delivery_"
                    "audit_watch_delivery_audit_receipt "
                    "to recompute; nothing is trusted "
                    "without it")
            return verify_hardening_audit_watch_delivery_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_watch_delivery_audit_receipt,
                hardening_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch":
            return watch_hardening_audit_watch_delivery_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_watch_delivery_audit_receipt,
                report=
                hardening_watch_delivery_audit_watch_delivery_report,
                hardening_watch_delivery_audit_watch_receipt=
                hardening_watch_delivery_audit_watch_receipt,
                policy=delivery_policy,
                previous=
                previous_hardening_watch_delivery_audit_watch_delivery_audit_watch,
                label=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_label,
                severities=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_severities,
                finding_growth=
                hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_growth,
                prior_delivery=
                hardening_watch_delivery_audit_watch_delivery_prior,
                now=hardening_watch_delivery_audit_watch_delivery_now
                or hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_verify":
            if hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit watch delivery audit watch "
                    "verify needs the hardening_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt to re-derive; "
                    "nothing is trusted without it")
            return verify_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch(
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt)
        if action in (
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_deliver"):
            if hardening_audit_watch_receipt is None:
                return _err(
                    "hardening audit watch delivery needs "
                    "a hash-verified "
                    "hardening_audit_watch_receipt; no "
                    "event is invented and nothing is sent")
            if delivery_policy is None:
                return _err(
                    "hardening audit watch delivery needs "
                    "an explicit allowlist "
                    "delivery_policy; no channel is "
                    "invented and nothing is sent")
            if action.endswith("_plan"):
                return plan_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery(
                    hardening_audit_watch_receipt,
                    delivery_policy,
                    prior_delivery=
                    hardening_watch_delivery_prior,
                    now=hardening_watch_delivery_now
                    or watch_delivery_now or now,
                    clock=delivery_clock)
            # No sender is injected on the tool/endpoint
            # surface, so surface deliver is a named
            # rung-down per envelope.
            return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch(
                hardening_audit_watch_receipt,
                delivery_policy,
                authorized=authorized,
                external_authorized=external_authorized,
                sender=sender,
                prior_delivery=
                hardening_watch_delivery_prior,
                now=hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_verify":
            if hardening_watch_delivery_report is None:
                return _err(
                    "hardening audit watch delivery "
                    "verify needs the "
                    "hardening_watch_delivery_report to "
                    "recompute; nothing is trusted "
                    "without it")
            return verify_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery(
                hardening_watch_delivery_report,
                hardening_audit_watch_receipt=
                hardening_audit_watch_receipt,
                policy=delivery_policy,
                prior_delivery=
                hardening_watch_delivery_prior,
                now=hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_audit":
            if hardening_watch_delivery_report is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit needs the "
                    "hardening_watch_delivery_report to "
                    "recompute; no report is invented "
                    "and nothing is sent")
            return audit_hardening_audit_watch_delivery(
                hardening_watch_delivery_report,
                hardening_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_prior,
                now=hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_verify":
            if hardening_watch_delivery_audit_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery "
                    "audit verify needs the "
                    "hardening_watch_delivery_audit_"
                    "receipt to recompute; nothing is "
                    "trusted without it")
            return verify_hardening_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_receipt,
                hardening_watch_delivery_report,
                hardening_audit_watch_receipt,
                delivery_policy,
                prior_delivery=
                hardening_watch_delivery_prior,
                now=hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_audit_watch":
            return watch_hardening_audit_watch_delivery_audit(
                hardening_watch_delivery_audit_receipt,
                report=hardening_watch_delivery_report,
                hardening_audit_watch_receipt=
                hardening_audit_watch_receipt,
                policy=delivery_policy,
                previous=
                previous_hardening_watch_delivery_audit_watch,
                label=
                hardening_watch_delivery_audit_watch_label,
                severities=
                hardening_watch_delivery_audit_watch_finding_severities,
                finding_growth=
                hardening_watch_delivery_audit_watch_finding_growth,
                prior_delivery=
                hardening_watch_delivery_prior,
                now=hardening_watch_delivery_now
                or watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_delivery_" \
                "audit_watch_verify":
            if hardening_watch_delivery_audit_watch_receipt \
                    is None:
                return _err(
                    "hardening audit watch delivery audit "
                    "watch verify needs the "
                    "hardening_watch_delivery_audit_watch_"
                    "receipt to re-derive; nothing is "
                    "trusted without it")
            return verify_hardening_audit_watch_delivery_audit_watch(
                hardening_watch_delivery_audit_watch_receipt)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch":
            return watch_alert_delivery_audit_watch_delivery_hardening_audit(
                watch_delivery_hardening_audit_receipt,
                report=watch_delivery_report,
                audit_watch_receipt=audit_watch_receipt,
                policy=delivery_policy,
                previous=previous_hardening_audit_watch,
                label=hardening_audit_watch_label,
                severities=
                hardening_audit_watch_finding_severities,
                finding_growth=
                hardening_audit_watch_finding_growth,
                prior_receipts=watch_delivery_receipts,
                prior_delivery=watch_delivery_prior,
                now=watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_watch_verify":
            if hardening_audit_watch_receipt is None:
                return _err(
                    "hardening audit watch verify needs "
                    "the hardening_audit_watch_receipt to "
                    "re-derive; nothing is trusted "
                    "without it")
            return verify_alert_delivery_audit_watch_delivery_hardening_audit_watch(
                hardening_audit_watch_receipt)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit":
            if watch_delivery_report is None:
                return _err(
                    "alert delivery audit watch delivery "
                    "hardening audit needs the "
                    "watch_delivery_report to audit; no "
                    "report is invented and nothing is sent")
            return audit_alert_delivery_audit_watch_delivery_hardening(
                watch_delivery_report,
                audit_watch_receipt=audit_watch_receipt,
                policy=delivery_policy,
                prior_receipts=watch_delivery_receipts,
                prior_delivery=watch_delivery_prior,
                now=watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_" \
                "hardening_audit_verify":
            if watch_delivery_hardening_audit_receipt is None:
                return _err(
                    "alert delivery audit watch delivery "
                    "hardening audit verify needs the "
                    "watch_delivery_hardening_audit_receipt "
                    "to recompute; nothing is trusted "
                    "without it")
            return verify_alert_delivery_audit_watch_delivery_hardening_audit(
                watch_delivery_hardening_audit_receipt,
                report=watch_delivery_report,
                audit_watch_receipt=audit_watch_receipt,
                policy=delivery_policy,
                prior_receipts=watch_delivery_receipts,
                prior_delivery=watch_delivery_prior,
                now=watch_delivery_now or now,
                clock=delivery_clock)
        if action == \
                "alert_delivery_audit_watch_delivery_verify":
            if watch_delivery_report is None:
                return _err(
                    "alert delivery audit watch delivery "
                    "verify needs the watch_delivery_report "
                    "to recompute; nothing is trusted "
                    "without it")
            return verify_alert_delivery_audit_watch_delivery(
                watch_delivery_report,
                audit_watch_receipt=audit_watch_receipt,
                policy=delivery_policy,
                prior_receipts=watch_delivery_receipts,
                prior_delivery=watch_delivery_prior,
                now=watch_delivery_now or now,
                clock=delivery_clock)
        if action in (
                "alert_delivery_audit_watch_delivery_plan",
                "alert_delivery_audit_watch_deliver"):
            if audit_watch_receipt is None:
                return _err(
                    "alert delivery audit watch delivery "
                    "needs a hash-verified "
                    "audit_watch_receipt; no event is "
                    "invented and nothing is sent")
            if delivery_policy is None:
                return _err(
                    "alert delivery audit watch delivery "
                    "needs an explicit allowlist "
                    "delivery_policy; no channel is "
                    "invented and nothing is sent")
            if action.endswith("_plan"):
                return plan_alert_delivery_audit_watch_delivery(
                    audit_watch_receipt, delivery_policy,
                    prior_receipts=watch_delivery_receipts,
                    prior_delivery=watch_delivery_prior,
                    now=watch_delivery_now or now,
                    clock=delivery_clock)
            # No sender is injected on the tool/endpoint
            # surface, so surface deliver is a named
            # rung-down per envelope.
            return deliver_alert_delivery_audit_watch(
                audit_watch_receipt, delivery_policy,
                authorized=authorized,
                external_authorized=external_authorized,
                sender=sender,
                prior_receipts=watch_delivery_receipts,
                prior_delivery=watch_delivery_prior,
                now=watch_delivery_now or now,
                clock=delivery_clock)
        if action == "alert_delivery_audit_watch_verify":
            if audit_watch_receipt is None:
                return _err(
                    "alert delivery audit watch verify needs "
                    "the audit_watch_receipt to re-derive; "
                    "nothing is trusted without it")
            return verify_alert_delivery_audit_watch(
                audit_watch_receipt)
        if action == "alert_delivery_audit_watch":
            return watch_alert_delivery_audit(
                delivery_audit,
                previous_audit_watch=previous_audit_watch,
                delivery_digest=delivery_digest,
                delivery_policy=delivery_policy,
                delivery_receipts=delivery_receipts,
                acknowledgements=acknowledgements,
                suppressions=suppressions,
                alert_first_seen=alert_first_seen, now=now,
                audit_cooldown_s=audit_cooldown_s,
                audit_dead_letter_after=
                audit_dead_letter_after,
                audit_watch_label=audit_watch_label,
                audit_watch_ack_rate_floor=
                audit_watch_ack_rate_floor,
                audit_watch_ack_rate_drop=
                audit_watch_ack_rate_drop,
                audit_watch_dead_letter_growth=
                audit_watch_dead_letter_growth,
                audit_watch_finding_severities=
                audit_watch_finding_severities)
        if action == "alert_delivery_audit_verify":
            if delivery_audit is None:
                return _err(
                    "alert delivery audit verify needs the "
                    "delivery_audit report to recompute; "
                    "nothing is trusted without it")
            return verify_alert_delivery_audit(delivery_audit)
        if action == "alert_delivery_audit" \
                and delivery_digest is not None:
            if delivery_policy is None:
                return _err(
                    "alert delivery audit needs an explicit "
                    "allowlist delivery_policy; no channel "
                    "is invented")
            return audit_alert_delivery(
                delivery_digest, delivery_policy,
                delivery_receipts,
                acknowledgements=acknowledgements,
                suppressions=suppressions,
                alert_first_seen=alert_first_seen, now=now,
                cooldown_s=audit_cooldown_s,
                dead_letter_after=audit_dead_letter_after,
                audit_format=audit_format)
        if action in ("alerts", "alert_ack",
                      "alert_delivery_plan", "alert_deliver",
                      "alert_delivery_audit"):
            book = ledger if ledger is not None else _LEDGER
            # Prior snapshots ride in from the caller; the
            # current dashboard is built read-only (injected
            # specs are named as such, the live surface resolves
            # the real registry) and appended unless the caller
            # already ended the chain with it. Tool ages come
            # from the current dashboard rows unless supplied.
            # Absent cap (None sentinel) defaults to 64 for
            # both the debt queue and the alert page; an
            # explicit cap above 256 refuses in
            # proof_trend_alerts, never clamped. Validate
            # before building so a refused cap does no work.
            if cap is not None:
                _bounded_int(cap, "cap", 1, MAX_ALERT_PAGE)
            dash_cap = 64 if cap is None else cap
            if specs is not None:
                current_dash = proof_coverage_dashboard(
                    specs, ledger=book, sweep=sweep_data,
                    max_age_s=max_age_s, cap=dash_cap, now=now)
            else:
                registry_resolved = resolve_registry(
                    _build_live_registry())
                resolved_specs = registry_resolved["specs"]
                fingerprint = _sha([{
                    "tool": name,
                    "contract_hash": contract_hash(
                        resolved_specs[name]),
                    "handler": _handler_identity(
                        resolved_specs[name]["fn"])["handler"],
                } for name in sorted(resolved_specs)])
                failed = registry_resolved["failed_modules"]
                current_dash = proof_coverage_dashboard(
                    resolved_specs, ledger=book, sweep=sweep_data,
                    max_age_s=max_age_s, cap=dash_cap, now=now,
                    denominator_source="live_registry_resolution",
                    registry_complete=(not failed
                                       if failed is not None
                                       else None),
                    failed_modules=failed,
                    unresolved_tools=[row["tool"] for row in
                                      registry_resolved[
                                          "unresolved"]],
                    registry_fingerprint=fingerprint)
            chain = list(snapshots or [])
            current_snap = current_dash["snapshot"]
            if not chain or not isinstance(chain[-1], dict) \
                    or chain[-1].get("snapshot_sha256") \
                    != current_snap["snapshot_sha256"]:
                chain.append(current_snap)
            ages = tool_ages
            if ages is None:
                ages = {row["tool"]: row["age_s"]
                        for row in current_dash["rows"]
                        if row["age_s"] is not None}
            # Delivery binds the full deduped page (cap 256)
            # so no alert is silently undelivered; alerts/ack
            # keep the absent-cap None sentinel -> 64.
            alert_cap = (MAX_ALERT_PAGE
                         if action in ("alert_delivery_plan",
                                       "alert_deliver",
                                       "alert_delivery_audit")
                         else 64 if cap is None else cap)
            digest = proof_trend_alerts(
                chain, thresholds=thresholds,
                acknowledgements=acknowledgements,
                suppressions=suppressions, tool_ages=ages,
                now=now, alert_format=alert_format,
                cap=alert_cap, offset=offset)
            if action == "alerts":
                digest["current_dashboard_receipt_sha256"] = \
                    current_dash["dashboard_receipt_sha256"]
                digest["current_denominator"] = \
                    current_dash["denominator"]
                return digest
            if action in ("alert_delivery_plan",
                          "alert_deliver",
                          "alert_delivery_audit"):
                if delivery_policy is None:
                    return _err(
                        "alert delivery needs an explicit "
                        "allowlist delivery_policy; no channel "
                        "is invented and nothing is sent")
                if action == "alert_delivery_audit":
                    return audit_alert_delivery(
                        digest, delivery_policy,
                        delivery_receipts,
                        acknowledgements=acknowledgements,
                        suppressions=suppressions,
                        alert_first_seen=alert_first_seen,
                        now=now,
                        cooldown_s=audit_cooldown_s,
                        dead_letter_after=
                        audit_dead_letter_after,
                        audit_format=audit_format)
                if action == "alert_delivery_plan":
                    return plan_alert_delivery(
                        digest, delivery_policy,
                        prior_receipts=delivery_receipts,
                        alert_first_seen=alert_first_seen,
                        now=now)
                return deliver_alert_digest(
                    digest, delivery_policy,
                    authorized=authorized,
                    external_authorized=external_authorized,
                    sender=sender,
                    prior_receipts=delivery_receipts,
                    alert_first_seen=alert_first_seen,
                    now=now)
            target = next(
                (a for a in digest["alerts"]
                 if a["dedupe_key"] == alert_dedupe_key), None)
            if target is None:
                # The ack target may sit beyond the page; widen
                # once to the full deduped set before refusing.
                full = proof_trend_alerts(
                    chain, thresholds=thresholds,
                    acknowledgements=acknowledgements,
                    suppressions=suppressions, tool_ages=ages,
                    now=now, cap=MAX_ALERT_PAGE)
                target = next(
                    (a for a in full["alerts"]
                     if a["dedupe_key"] == alert_dedupe_key),
                    None)
            if target is None:
                return _err(
                    f"no alert with dedupe_key "
                    f"{alert_dedupe_key!r} in the current "
                    "evidence; nothing acknowledged",
                    "unknown_alert")
            return acknowledge_proof_alert(
                target, actor=actor, reason=reason,
                expires_at=expires_at,
                acknowledgements=acknowledgements, now=now)
        if action == "dashboard":
            book = ledger if ledger is not None else _LEDGER
            # Absent cap (None sentinel) defaults to the debt
            # queue bound; an explicit cap above it refuses,
            # never clamps or reinterpreted as the default.
            debt_cap = 64 if cap is None else cap
            if specs is not None:
                return proof_coverage_dashboard(
                    specs, ledger=book, sweep=sweep_data,
                    prior_snapshot=prior_snapshot,
                    max_age_s=max_age_s, cap=debt_cap,
                    offset=offset,
                    dashboard_format=dashboard_format, now=now)
            resolved = resolve_registry(_build_live_registry())
            resolved_specs = resolved["specs"]
            fingerprint = _sha([{
                "tool": name,
                "contract_hash": contract_hash(
                    resolved_specs[name]),
                "handler": _handler_identity(
                    resolved_specs[name]["fn"])["handler"],
            } for name in sorted(resolved_specs)])
            failed = resolved["failed_modules"]
            return proof_coverage_dashboard(
                resolved_specs, ledger=book, sweep=sweep_data,
                prior_snapshot=prior_snapshot,
                max_age_s=max_age_s, cap=debt_cap, offset=offset,
                dashboard_format=dashboard_format, now=now,
                denominator_source="live_registry_resolution",
                registry_complete=(not failed
                                   if failed is not None
                                   else None),
                failed_modules=failed,
                unresolved_tools=[row["tool"] for row in
                                  resolved["unresolved"]],
                registry_fingerprint=fingerprint)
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
            "opted-in live handlers, fixture never relabeled), "
            "and a proof coverage dashboard over the registry "
            "denominator (per-tool live/fixture/contract-only/"
            "blocked/stale/missing state from ledger+sweep "
            "evidence, department/capability/surface "
            "breakdowns, hash-bound snapshot trend, top debt "
            "queue in paydown order, escaped markdown/html/"
            "ascii rendering; fixture never counted live, "
            "unknown denominator named with null percentages; "
            "dashboard is a read, executes nothing), "
            "proof trend alerts over hash-bound snapshots "
            "(coverage regression beyond strict thresholds, "
            "denominator change named never rebaselined, "
            "fixture-inflation detection, debt-queue growth, "
            "stale-age breach; severity, evidence hashes, "
            "recomputable deltas, dedupe by rule+evidence, "
            "hash-chained acknowledgement receipts with actor "
            "and expiry that never delete history or count as "
            "a fix, receipted quiet-period suppressions, "
            "escaped digest only with no external send; an "
            "alert is a signal, never proof), and authorized "
            "alert delivery/escalation (allowlisted channels, "
            "injected sender seam only, fixture delivery "
            "never live, ack pauses delivery but is not a "
            "fix, unacked critical/high age-tier escalation, "
            "hash-chained delivery receipts, delivered "
            "envelopes never re-sent), and a read-only "
            "delivery audit (chain recomputation, "
            "ack-not-fixed and fixture-never-live critical "
            "findings, allowlist/escalation-tier/dedupe/"
            "cooldown and partial/failed/dead-letter "
            "completeness in a closed finding vocabulary, "
            "secret-shaped evidence refused without echo, "
            "escaped digest, unkeyed audit receipt with a "
            "verify action refusing forged authority; "
            "audit sends and appends nothing), and a "
            "receipt-only delivery audit watch (one audit "
            "poll vs caller-owned previous receipt "
            "hash-verified strict, thresholds sealed/hashed, "
            "baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, verify re-derives, no scheduler, "
            "persistence or external send), and authorized "
            "audit-watch delivery (hash-verified watch "
            "receipt events to allowlisted channels, "
            "injected sender seam only, no_change quiet, "
            "fixture never live, ack never a fix, "
            "hash-chained receipts, delivered envelopes "
            "never re-sent, verify recomputes). "
            "This tool is not read-only: "
            "run/fuzz/sweep_run/live_sweep_run/"
            "ledger_paydown_run execute "
            "other tools and append ledger entries, "
            "ledger_import extends the ledger, "
            "alert_ack records an acknowledgement "
            "receipt, alert_deliver and "
            "alert_delivery_audit_watch_deliver and "
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_deliver and "
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_deliver and "
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "deliver and "
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver send only "
            "through an operator-injected sender under "
            "strict authorization (no sender on the "
            "tool/endpoint surface, named rung-down). "
            "action=<status|contract|generate|run|fuzz|mutate|"
            "ask|sweep|sweep_run|live_sweep|live_sweep_run|"
            "ledger_summary|ledger_latest|ledger_stale|"
            "ledger_export|ledger_import|ledger_paydown_plan|"
            "ledger_paydown_run|dashboard|alerts|alert_ack|"
            "alert_delivery_plan|alert_deliver|"
            "alert_delivery_audit|"
            "alert_delivery_audit_verify|"
            "alert_delivery_audit_watch|"
            "alert_delivery_audit_watch_verify|"
            "alert_delivery_audit_watch_delivery_plan|"
            "alert_delivery_audit_watch_deliver|"
            "alert_delivery_audit_watch_delivery_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_deliver|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit_watch|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_plan|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_deliver|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_plan|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_deliver|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_verify|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch|"
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_verify>; "
            "plain words via "
            "text='verify tool <name> seed 7', 'fuzz <name>', "
            "'sweep registry proofs', 'live registry proof "
            "sweep', 'run live registry proof sweep cap 32', "
            "'proof ledger summary', 'plan stale proof "
            "paydown', 'run pay down stale proofs', 'proof "
            "coverage dashboard markdown', 'proof trend "
            "alerts markdown', 'proof alert delivery "
            "plan', 'proof alert delivery audit', "
            "'proof alert delivery audit watch', or "
            "'proof alert delivery audit watch delivery "
            "plan', 'proof alert delivery audit watch "
            "delivery hardening audit', 'proof alert delivery "
            "hardening audit watch', 'proof alert delivery "
            "hardening audit watch delivery plan', 'proof "
            "alert delivery hardening audit watch delivery "
            "audit watch delivery plan', 'audit "
            "proof alert delivery hardening audit "
            "watch delivery', 'watch proof alert "
            "delivery hardening audit watch delivery "
            "audit', 'audit proof alert delivery "
            "hardening audit watch delivery audit "
            "watch delivery', 'watch proof alert "
            "delivery hardening audit watch delivery "
            "audit watch delivery audit', 'plan proof "
            "alert delivery hardening audit watch "
            "delivery audit watch delivery audit watch "
            "delivery', 'audit proof alert delivery "
            "hardening audit watch delivery audit watch "
            "delivery audit watch delivery', 'watch "
            "proof alert delivery hardening audit "
            "watch delivery audit watch delivery "
            "audit watch delivery audit', "
            "'plan proof alert delivery hardening audit "
            "watch delivery audit watch delivery audit "
            "watch delivery audit watch delivery', 'audit "
            "proof alert delivery hardening audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery', 'watch "
            "proof alert delivery hardening audit "
            "watch delivery audit watch delivery "
            "audit watch delivery audit watch "
            "delivery audit' "
            "(negation/plan-only never executes; "
            "dashboard/alerts/delivery-plan/audit/watch/"
            "watch-delivery-plan never "
            "execute or send, plain words never send). "
            "Caps "
            "refuse, never clamp."),
        capability=Capability.VERIFY_RUN,
        annotations={"read_only": False, "destructive": False,
                     "idempotent": False, "open_world": True},
        needs_brain=False,
        result_protocol="dict_ok",
        effects=_EFFECT_CARRIES_CONTENT,
        metadata={"graph": {
            "inputs": ["text.query", "tool.name"],
            "outputs": ["proof.receipt",
                        "proof.alert_delivery_audit_watch_receipt",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_receipt",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_report",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_receipt",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_"
                        "audit_watch_receipt",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_"
                        "audit_watch_delivery_report",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_"
                        "audit_watch_delivery_audit_receipt",
                        "proof.alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_"
                        "audit_watch_delivery_"
                        "audit_watch_receipt"],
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
                      dashboard_format: str = "json",
                      alert_format: str = "json",
                      ) -> dict[str, Any]:
        return verification_fabric(
            action, tool=tool, text=text, seed=seed, count=count,
            deadline_s=deadline_s, total_budget_s=total_budget_s,
            cap=cap, offset=offset,
            sweep_deadline_s=sweep_deadline_s,
            max_age_s=max_age_s,
            expected_plan_hash=expected_plan_hash or None,
            append_ledger=append_ledger,
            ledger_data=ledger_data,
            dashboard_format=dashboard_format,
            alert_format=alert_format)
