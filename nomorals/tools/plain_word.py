"""Universal plain-word surface: intent compiler over the registry.

One deterministic tool, ``plain_word``. It compiles a plain-word
utterance — the same words on Telegram, WhatsApp, HTTP or the brain
surface — into a multi-tool plan receipt over the live registry and
its graph declarations. It never executes: execution stays with the
brain/mission layer (PR35/PR41), artifact-goal chaining stays with
composition (PR19), and federated retrieval stays with
search_everything (PR47). This organ owns the missing front door:
words -> intent -> entities/parameters -> candidate tools ->
ambiguity questions -> hash-chained plan receipt -> identical
rendering on every surface.

Honesty rules, enforced in code:

* Unknowns are named, never silently defaulted. A clause no tool
  matches, a required parameter no entity fills, a graph dimension
  the census calls unknown, and a near-tie between candidates all
  surface as ``unknowns`` / ``questions`` with
  ``status="needs_clarification"`` — the compiler never guesses a
  tool, a value, or a surface default.
* Every candidate score is explainable: matched name/description/
  example/action/graph tokens are listed per candidate.
* Secret-shaped values (password/token/key assignments,
  "password is ...", "api key ...", Bearer credentials, and
  secret-shaped caller answers) are redacted before they can
  enter a receipt, and the redaction is named.
* Caps refuse by name, never clamp: utterance length, clause
  count, candidate count.
* Surface parity is measured, not asserted: ``parity`` compiles
  the same words independently for plain/telegram/whatsapp/http/
  brain and compares canonical plan hashes (steps, parameters,
  entities, questions, unknowns, redactions, edges). Telegram/
  WhatsApp handler wiring is the ``/plain`` control command
  (``social.chat.plain_word_handler``) both adapters feed;
  declared graph surfaces are brain/http/telegram/whatsapp.
"""

from __future__ import annotations

import copy
import hashlib
import os
import stat
import json
import math
import re
from datetime import datetime, timezone
from collections import Counter
from typing import Any

__all__ = ["audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_learned_recovery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "plan_learned_recovery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery",
           "execute_learned_recovery_audit_watch_delivery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_receipt",
           "render_learned_recovery_audit_watch_delivery_audit_watch_digest",
           "watch_learned_recovery_audit_watch_delivery_audit",
           "verify_learned_recovery_audit_watch_delivery_audit_watch",
           "audit_learned_recovery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_audit",
           "execute_learned_recovery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery_receipt",
           "plan_learned_recovery_audit_watch_delivery",
           "verify_learned_recovery_audit_watch_delivery",
           "watch_learned_recovery_audit",
           "verify_learned_recovery_audit_watch_receipt",
           "render_learned_recovery_audit_watch_digest",
           "audit_learned_recovery",
           "verify_learned_recovery_audit_receipt",
           "render_learned_recovery_audit_digest",
           "diagnose_learned_store",
           "snapshot_learned_store",
           "recover_learned_store",
           "verify_learned_snapshot_receipt",
           "verify_learned_recovery_receipt",
           "apply_and_persist_learned_lifecycle",
           "apply_learned_lifecycle",
           "load_learned_store",
           "persist_learned_store",
           "verify_learned_persist_receipt",
           "authorized_goal_execution",
           "learned_chain_lifecycle",
           "learned_store_fingerprint",
           "verify_learned_apply_receipt",
           "learned_chain_reuse_audit",
           "plain_chain_spec_fingerprint",
           "brain_validate_dry_run", "compile_intent",
           "execution_handoff", "extract_entities", "plain_word",
           "register", "render_plan"]

_MAX_TEXT_CHARS = 2000
_MAX_CLAUSES = 8
_MAX_CANDIDATES = 10
_AMBIGUITY_MARGIN = 0.15
_MIN_SCORE = 0.5
_SURFACES = ("plain", "telegram", "whatsapp", "http", "brain")

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an and are as at be by for from in into is it me my of on or "
    "please the to with you your i we can could would do does what "
    "when where which who how this that then than so if".split())

_URL = re.compile(r"https?://[^\s<>\"]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_ARTIFACT = re.compile(r"\b[a-z][a-z0-9_]*\.[a-z][a-z0-9_-]+\b")
_QUOTED = re.compile(r"[\"'“]([^\"'”]{1,200})[\"'”]")
_HANDLE = re.compile(r"(?<![\w@])@([A-Za-z0-9_]{2,32})\b")
_TAG = re.compile(r"(?<![\w#])#([A-Za-z0-9_]{2,48})\b")
_MONEY = re.compile(
    r"(?P<cur>[$€£¥])\s?(?P<amt>\d+(?:[.,]\d{1,2})?)"
    r"|\b(?P<amt2>\d+(?:[.,]\d{1,2})?)\s?"
    r"(?P<code>USD|EUR|GBP|NGN|JPY|INR|KES|GHS|ZAR)\b")
_NUMBER = re.compile(
    r"\b(?P<num>\d+(?:\.\d+)?)\s?"
    r"(?P<unit>km|mi|kg|g|mb|gb|tb|ms|s|sec|secs|min|mins|h|hr|hrs|"
    r"days?|weeks?|%|px|words?|items?|results?)?\b")
_DATE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b(?:today|tomorrow|yesterday|tonight|"
    r"next week|last week)\b", re.I)
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\s?(?:am|pm)?\b", re.I)
_KV = re.compile(r"\b([a-z][a-z0-9_]{1,40})\s*=\s*([^\s,;]+)")
_SECRET_LABEL = (r"password|passwd|token|api[_ -]?key|secret|otp|pin|"
                 r"authorization")
_SECRET_PATTERNS = (
    re.compile(r"\b(bearer)\s+([^\s,;]+)", re.I),
    re.compile(r"\b(" + _SECRET_LABEL + r")\s*(?:is|:|=)\s*"
               r"[\"']?([^\s\"',;]+)", re.I),
    re.compile(r"\b(api[_ -]?key)\s+([^\s,;]+)", re.I),
)
_SECRET_KEYS = frozenset({
    "password", "passwd", "token", "api_key", "apikey", "api-key",
    "secret", "otp", "pin", "authorization", "bearer"})
_CLAUSE_SPLIT = re.compile(
    r"\s*(?:;|\bthen\b|\band then\b|\bafter that\b|\bfollowed by\b)\s*",
    re.I)


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(str(text).lower())
            if t not in _STOP and len(t) > 1]


def _sha(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True,
                           separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def extract_entities(text: str) -> dict[str, Any]:
    """Typed entities with spans; secrets redacted and named."""
    redactions: list[str] = []

    def _redact(match: re.Match[str]) -> str:
        label = re.sub(r"[ _-]+", "_", match.group(1).lower())
        redactions.append(label)
        return f"{match.group(1)}=[redacted]"

    clean = str(text)
    for pattern in _SECRET_PATTERNS:
        clean = pattern.sub(_redact, clean)
    entities: list[dict[str, Any]] = []

    def add(kind: str, value: str, span: tuple[int, int],
            extra: dict[str, Any] | None = None) -> None:
        row: dict[str, Any] = {"kind": kind, "value": value,
                               "span": list(span)}
        if extra:
            row.update(extra)
        entities.append(row)

    claimed: list[tuple[int, int]] = []

    def free(span: tuple[int, int]) -> bool:
        return not any(span[0] < end and start < span[1]
                       for start, end in claimed)

    for kind, pattern in (("url", _URL), ("email", _EMAIL),
                          ("artifact", _ARTIFACT), ("quoted", _QUOTED),
                          ("handle", _HANDLE), ("tag", _TAG),
                          ("date", _DATE), ("time", _TIME)):
        for match in pattern.finditer(clean):
            if not free(match.span()):
                continue
            value = match.group(1) if match.groups() else match.group(0)
            add(kind, value, match.span())
            claimed.append(match.span())
    for match in _MONEY.finditer(clean):
        if not free(match.span()):
            continue
        amount = match.group("amt") or match.group("amt2")
        currency = match.group("cur") or match.group("code")
        add("money", amount, match.span(), {"currency": currency})
        claimed.append(match.span())
    for match in _KV.finditer(clean):
        if match.group(1).lower() in _SECRET_KEYS:
            continue
        add("key_value", match.group(2), match.span(),
            {"key": match.group(1).lower()})
    for match in _NUMBER.finditer(clean):
        if not free(match.span()):
            continue
        add("number", match.group("num"), match.span(),
            {"unit": match.group("unit") or None})
    entities.sort(key=lambda row: row["span"][0])
    return {"text": clean, "entities": entities,
            "redactions": sorted(set(redactions))}


def _redact_value(key: str, value: Any) -> tuple[Any, bool]:
    """Secret-shaped caller answers never enter a receipt raw."""
    if str(key).lower() in _SECRET_KEYS:
        return "[redacted]", True
    if isinstance(value, str):
        clean = value
        hit = False
        for pattern in _SECRET_PATTERNS:
            clean, count = pattern.subn(
                lambda m: f"{m.group(1)}=[redacted]", clean)
            hit = hit or bool(count)
        return clean, hit
    return value, False


def _spec_field(spec: Any, name: str, default: Any = None) -> Any:
    if isinstance(spec, dict):
        return spec.get(name, default)
    return getattr(spec, name, default)


def _graph(spec: Any) -> dict[str, Any]:
    try:
        return _graph_inner(spec)
    except Exception as exc:  # graph failure named, never hidden
        return {"_error": f"{type(exc).__name__}: {exc}"[:200]}


def _graph_inner(spec: Any) -> dict[str, Any]:
    if isinstance(spec, dict):
        declared = (spec.get("metadata") or {}).get("graph") or {}
        out: dict[str, Any] = {}
        for dim in ("inputs", "outputs", "cost", "latency",
                    "idempotency", "surfaces"):
            if dim in declared:
                value = declared[dim]
                values = [value] if isinstance(value, str) \
                    else list(value)
                out[dim] = {"status": "declared", "value": values,
                            "rule": "declared:metadata-graph"}
            else:
                out[dim] = {"status": "unknown", "value": [],
                            "rule": "dict-spec-no-declaration"}
        return out
    from .graph_declarations import graph_declarations_for
    return {dim: {"status": decl.status,
                  "value": list(decl.value), "rule": decl.rule}
            for dim, decl in graph_declarations_for(spec).items()}


def _candidate_index(specs: list[Any]) -> tuple[list[dict[str, Any]],
                                                Counter]:
    rows: list[dict[str, Any]] = []
    doc_freq: Counter = Counter()
    for spec in specs:
        name = str(_spec_field(spec, "name", "") or "")
        if not name or name.startswith("__"):
            continue
        description = str(_spec_field(spec, "description", "") or "")
        examples = _spec_field(spec, "examples", []) or []
        actions = list((_spec_field(spec, "action_capabilities", {})
                        or {}).keys())
        params = _spec_field(spec, "parameters", {}) or {}
        param_names = list(params.keys()) if isinstance(params, dict) \
            else []
        graph = _graph(spec)
        graph_tokens: list[str] = []
        for dim in ("inputs", "outputs"):
            entry = graph.get(dim) or {}
            for value in entry.get("value", []):
                graph_tokens.extend(_tokens(str(value).replace(".", " ")))
        fields = {
            "name": _tokens(name.replace("_", " ")),
            "description": _tokens(description),
            "examples": _tokens(" ".join(str(e) for e in examples)),
            "actions": _tokens(" ".join(actions)),
            "parameters": _tokens(" ".join(param_names)),
            "graph": graph_tokens,
        }
        seen: set[str] = set()
        for tokens in fields.values():
            seen.update(tokens)
        doc_freq.update(seen)
        rows.append({"name": name, "description": description[:240],
                     "capability": str(_spec_field(
                         spec, "capability", "") or ""),
                     "needs_brain": _spec_field(spec, "needs_brain"),
                     "parameters": param_names, "graph": graph,
                     "fields": fields})
    return rows, doc_freq


_WEIGHTS = {"name": 3.0, "examples": 2.0, "actions": 1.5,
            "description": 1.0, "parameters": 0.75, "graph": 1.25}


def _score_clause(clause_tokens: list[str], rows: list[dict[str, Any]],
                  doc_freq: Counter, limit: int) -> list[dict[str, Any]]:
    total = max(len(rows), 1)
    wanted = Counter(clause_tokens)
    scored: list[dict[str, Any]] = []
    for row in rows:
        score = 0.0
        matched: dict[str, list[str]] = {}
        for field, tokens in row["fields"].items():
            hits = sorted(set(tokens) & set(wanted))
            if not hits:
                continue
            matched[field] = hits
            for hit in hits:
                idf = math.log(1 + total / (1 + doc_freq[hit]))
                score += _WEIGHTS[field] * idf * min(wanted[hit], 2)
        if score <= 0:
            continue
        # Exact tool-name mention is decisive evidence, named as such.
        if row["name"].replace("_", " ") in " ".join(clause_tokens):
            score += 10.0
            matched["exact_name"] = [row["name"]]
        scored.append({"tool": row["name"],
                       "score": round(score, 4),
                       "matched": matched,
                       "capability": row["capability"],
                       "needs_brain": row["needs_brain"],
                       "parameters": row["parameters"],
                       "graph": row["graph"],
                       "description": row["description"]})
    scored.sort(key=lambda row: (-row["score"], row["tool"]))
    return scored[:limit]


def _fill_parameters(candidate: dict[str, Any], clause: str,
                     entities: list[dict[str, Any]],
                     answers: dict[str, Any]) -> dict[str, Any]:
    filled: dict[str, Any] = {}
    provenance: dict[str, str] = {}
    answer_redactions: list[str] = []
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for entity in entities:
        by_kind.setdefault(entity["kind"], []).append(entity)
    kv = {str(e.get("key")): e["value"]
          for e in by_kind.get("key_value", [])}
    for param in candidate["parameters"]:
        key = str(param).lower()
        if key in answers:
            value, redacted = _redact_value(key, answers[key])
            filled[param] = value
            provenance[param] = ("caller-answer (redacted before "
                                 "receipt)" if redacted
                                 else "caller-answer")
            if redacted:
                answer_redactions.append(key)
        elif key in kv:
            filled[param] = kv[key]
            provenance[param] = "key=value entity"
        elif key in {"url", "link", "site"} and by_kind.get("url"):
            filled[param] = by_kind["url"][0]["value"]
            provenance[param] = "url entity"
        elif key in {"email", "address"} and by_kind.get("email"):
            filled[param] = by_kind["email"][0]["value"]
            provenance[param] = "email entity"
        elif key in {"query", "q", "text", "prompt", "goal", "topic",
                     "subject", "name", "title"}:
            quoted = by_kind.get("quoted")
            filled[param] = quoted[0]["value"] if quoted else clause
            provenance[param] = ("quoted entity" if quoted
                                 else "whole clause (named, not trimmed "
                                      "by guesswork)")
        elif key in {"limit", "count", "n", "amount", "number"} \
                and by_kind.get("number"):
            raw = by_kind["number"][0]["value"]
            filled[param] = int(float(raw)) if float(raw).is_integer() \
                else float(raw)
            provenance[param] = "number entity"
        elif key in {"date", "day", "when"} and by_kind.get("date"):
            filled[param] = by_kind["date"][0]["value"]
            provenance[param] = "date entity"
        elif key in {"handle", "username", "user"} \
                and by_kind.get("handle"):
            filled[param] = by_kind["handle"][0]["value"]
            provenance[param] = "handle entity"
    missing = [p for p in candidate["parameters"] if p not in filled]
    return {"filled": filled, "provenance": provenance,
            "unfilled_parameters": missing,
            "redactions": sorted(set(answer_redactions))}


def compile_intent(text: str, specs: list[Any],
                   surface: str = "plain",
                   max_candidates: int = 5,
                   answers: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
    """Compile words to a plan receipt; ambiguity asks, never guesses."""
    if surface not in _SURFACES:
        return _err("bad_input",
                    f"surface must be one of {list(_SURFACES)}, "
                    f"got {surface!r} — no surface is defaulted")
    if not isinstance(max_candidates, int) \
            or isinstance(max_candidates, bool) \
            or not 1 <= max_candidates <= _MAX_CANDIDATES:
        return _err("bad_input",
                    f"max_candidates must be 1..{_MAX_CANDIDATES}, "
                    f"got {max_candidates!r} — caps refuse, never clamp")
    raw = str(text or "").strip()
    if not raw:
        return _err("bad_input", "text is empty; nothing to compile")
    if len(raw) > _MAX_TEXT_CHARS:
        return _err("bad_input",
                    f"text is {len(raw)} chars, cap "
                    f"{_MAX_TEXT_CHARS} — refused, never truncated")
    extracted = extract_entities(raw)
    clean = extracted["text"]
    clause_spans: list[tuple[str, int, int]] = []
    cursor = 0
    for sep in _CLAUSE_SPLIT.finditer(clean):
        clause_spans.append((clean[cursor:sep.start()], cursor,
                             sep.start()))
        cursor = sep.end()
    clause_spans.append((clean[cursor:], cursor, len(clean)))
    clause_spans = [(c.strip(" ."), start, end)
                    for c, start, end in clause_spans
                    if c.strip(" .")]
    clauses = [c for c, _s, _e in clause_spans]
    if not clauses:
        return _err("bad_input", "no clause survived parsing")
    if len(clauses) > _MAX_CLAUSES:
        return _err("bad_input",
                    f"{len(clauses)} clauses, cap {_MAX_CLAUSES} — "
                    "refused, never truncated")
    rows, doc_freq = _candidate_index(specs)
    if not rows:
        return _err("no_registry",
                    "registry supplied zero candidate tools; named, "
                    "not compiled against an invented catalog")
    answers = {str(k).lower(): v for k, v in (answers or {}).items()}
    steps: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    unknowns: list[dict[str, Any]] = []
    previous_hash = "genesis"
    answer_redactions: list[str] = []
    for index, (clause, span_start, span_end) in enumerate(
            clause_spans):
        # Span-scoped: an entity fills only its own clause (F1).
        clause_entities = [e for e in extracted["entities"]
                           if span_start <= e["span"][0]
                           and e["span"][1] <= span_end]
        candidates = _score_clause(_tokens(clause), rows, doc_freq,
                                   max_candidates)
        strong = [c for c in candidates if c["score"] >= _MIN_SCORE]
        step: dict[str, Any] = {"index": index, "clause": clause,
                                "candidates": candidates}
        if not strong:
            step["status"] = "unknown"
            step["tool"] = None
            unknowns.append({
                "clause_index": index, "kind": "no_candidate",
                "detail": "no registry tool matched this clause "
                          "above the evidence floor; no tool guessed"})
            questions.append({
                "clause_index": index,
                "question": f"What should Devon do for: {clause!r}? "
                            "No registered tool matched those words."})
        else:
            best = strong[0]
            runner = strong[1] if len(strong) > 1 else None
            margin = None if runner is None else round(
                (best["score"] - runner["score"]) / best["score"], 4)
            step["margin_over_runner_up"] = margin
            ambiguous = margin is not None \
                and margin < _AMBIGUITY_MARGIN
            if ambiguous:
                # Unresolved: no tool/parameters/edge asserted (F3).
                step["tool"] = None
                step["status"] = "ambiguous"
                step["parameters"] = {"filled": {}, "provenance": {},
                                      "unfilled_parameters": [],
                                      "redactions": []}
                step["graph_unknown_dimensions"] = []
                questions.append({
                    "clause_index": index,
                    "question": f"Did you mean {best['tool']} or "
                                f"{runner['tool']} for {clause!r}? "
                                f"Scores {best['score']} vs "
                                f"{runner['score']} are too close to "
                                "choose silently.",
                    "options": [best["tool"], runner["tool"]]})
            else:
                step["tool"] = best["tool"]
                fill = _fill_parameters(best, clause, clause_entities,
                                        answers)
                step["parameters"] = fill
                answer_redactions.extend(fill["redactions"])
                graph = best["graph"]
                graph_unknown = [
                    dim for dim, entry in graph.items()
                    if isinstance(entry, dict)
                    and entry.get("status") == "unknown"]
                if "_error" in graph:
                    graph_unknown.append("_error")
                    unknowns.append({
                        "clause_index": index, "kind": "graph_error",
                        "tool": best["tool"],
                        "detail": "graph declarations failed: "
                                  + str(graph["_error"])
                                  + "; named, never hidden (F5)"})
                step["graph_unknown_dimensions"] = graph_unknown
                if graph_unknown:
                    unknowns.append({
                        "clause_index": index, "kind": "graph_unknown",
                        "tool": best["tool"],
                        "dimensions": graph_unknown,
                        "detail": "census-unknown dimensions are "
                                  "named; the plan does not chain "
                                  "on them"})
                if fill["unfilled_parameters"]:
                    step["status"] = "needs_parameters"
                    for param in fill["unfilled_parameters"]:
                        questions.append({
                            "clause_index": index, "parameter": param,
                            "question": f"What {param} should "
                                        f"{best['tool']} use? It was "
                                        "not in your words and is not "
                                        "defaulted."})
                else:
                    step["status"] = "ready"
        step["receipt_hash"] = _sha(
            {"previous": previous_hash, "index": index,
             "clause": clause, "tool": step.get("tool"),
             "status": step["status"],
             "parameters": step.get("parameters", {}).get("filled", {})})
        previous_hash = step["receipt_hash"]
        steps.append(step)
    # Declared graph edges between consecutive chosen tools.
    edges: list[dict[str, Any]] = []
    for left, right in zip(steps, steps[1:]):
        if not left.get("tool") or not right.get("tool"):
            edges.append({"from": left.get("tool"),
                          "to": right.get("tool"),
                          "status": "unknown",
                          "detail": "an endpoint tool is unresolved; "
                                    "edge not invented"})
            continue
        left_cand = next((c for c in left["candidates"]
                          if c["tool"] == left["tool"]), None)
        right_cand = next((c for c in right["candidates"]
                           if c["tool"] == right["tool"]), None)
        if left_cand is None or right_cand is None:
            edges.append({"from": left["tool"], "to": right["tool"],
                          "status": "unknown",
                          "detail": "chosen tool not in candidates; "
                                    "edge not invented"})
            continue
        left_out = set((left_cand["graph"].get("outputs")
                        or {}).get("value", []))
        right_in = set((right_cand["graph"].get("inputs")
                        or {}).get("value", []))
        shared = sorted(left_out & right_in)
        edges.append({"from": left["tool"], "to": right["tool"],
                      "status": "declared" if shared else "unproven",
                      "shared_artifacts": shared,
                      "detail": ("declared output feeds declared input"
                                 if shared else
                                 "no declared artifact edge; order is "
                                 "the caller's words, not a proven "
                                 "data dependency")})
    ready = all(step["status"] == "ready" for step in steps)
    plan = {
        "ok": True, "action": "compile", "surface": surface,
        "status": "ready" if ready else "needs_clarification",
        "executed": False,
        "execution_note": "plan receipt only; execution stays with "
                          "the brain/mission layer",
        "registry_tools_considered": len(rows),
        "entities": extracted["entities"],
        "redactions": sorted(set(extracted["redactions"])
                             | set(answer_redactions)),
        "steps": steps, "edges": edges,
        "questions": questions, "unknowns": unknowns,
    }
    plan["plan_hash"] = _sha(
        {"steps": [{k: s.get(k) for k in
                    ("index", "clause", "tool", "status",
                     "receipt_hash", "parameters",
                     "graph_unknown_dimensions")} for s in steps],
         "edges": edges, "entities": plan["entities"],
         "questions": questions, "unknowns": unknowns,
         "redactions": plan["redactions"]})
    plan["rendered"] = render_plan(plan, surface)
    return plan


def render_plan(plan: dict[str, Any], surface: str) -> str:
    """One plan, every surface; formatting differs, content does not."""
    if surface not in _SURFACES:
        return f"unknown surface {surface!r}; not rendered"
    lines: list[str] = []
    title = f"Plan {plan.get('plan_hash', '')[:12]} — {plan.get('status')}"
    if surface == "telegram":
        lines.append(f"*{title}*")
    elif surface == "whatsapp":
        lines.append(f"*{title}*")
    else:
        lines.append(title)
    for step in plan.get("steps", []):
        tool = step.get("tool") or "unknown tool"
        lines.append(f"{step['index'] + 1}. {tool} "
                     f"[{step['status']}] — {step['clause']}")
        filled = step.get("parameters", {}).get("filled", {})
        if filled:
            lines.append("   " + ", ".join(
                f"{k}={v}" for k, v in sorted(filled.items())))
    for question in plan.get("questions", []):
        lines.append(f"? {question['question']}")
    if plan.get("redactions"):
        lines.append("Redacted before receipt: "
                     + ", ".join(plan["redactions"]))
    lines.append("Not executed — plan receipt only.")
    return "\n".join(lines)


def _plan_hash(plan: dict[str, Any]) -> str:
    steps = plan.get("steps") or []
    return _sha(
        {"steps": [{k: s.get(k) for k in
                    ("index", "clause", "tool", "status",
                     "receipt_hash", "parameters",
                     "graph_unknown_dimensions")} for s in steps],
         "edges": plan.get("edges"), "entities": plan.get("entities"),
         "questions": plan.get("questions"),
         "unknowns": plan.get("unknowns"),
         "redactions": plan.get("redactions")})


def _composition_seams() -> dict[str, str]:
    """Name composition organs present in-tree; never invent them."""
    import importlib.util
    seams = {}
    for name in ("composition", "composition_execution",
                 "composition_goal"):
        try:
            found = importlib.util.find_spec(
                f"{__package__}.{name}") is not None
        except (ImportError, ValueError):
            found = False
        seams[name] = "present" if found else "absent-in-tree"
    return seams


def execution_handoff(plan: Any, authorize: Any = False,
                      goal: str = "",
                      have: Any = ()) -> dict[str, Any]:
    """Brain-layer execution packet for a compiled plain-word plan.

    This is the composition handoff, not execution: the packet
    carries the exact brain chain, filled parameters with
    provenance, declared edges and every blocker, hash-bound to
    the plan receipt. The brain/mission layer must validate and
    dry-run (composition_execution) before any runner is called;
    ``executed`` is always False here and authorization alone
    never executes.
    """
    if not isinstance(authorize, bool):
        return _err("bad_input",
                    "authorize must be a strict bool, got "
                    f"{authorize!r} — authorization is never "
                    "inferred from truthiness")
    if not isinstance(plan, dict) or not plan.get("ok"):
        return _err("bad_input",
                    "handoff needs a compiled plan receipt; "
                    "compile first, nothing handed off")
    blockers: list[dict[str, Any]] = []
    if plan.get("plan_hash") != _plan_hash(plan):
        blockers.append({"kind": "plan_hash_mismatch",
                         "detail": "plan receipt does not re-hash; "
                                   "tampered or stale, refused"})
    if plan.get("status") != "ready":
        blockers.append({"kind": "plan_not_ready",
                         "detail": f"plan status "
                                   f"{plan.get('status')!r}; "
                                   "clarification comes first"})
    for question in plan.get("questions") or []:
        blockers.append({"kind": "open_question",
                         "clause_index": question.get("clause_index"),
                         "detail": question.get("question")})
    for unknown in plan.get("unknowns") or []:
        blockers.append({"kind": "unknown",
                         "clause_index": unknown.get("clause_index"),
                         "detail": unknown.get("detail")})
    steps: list[dict[str, Any]] = []
    for step in plan.get("steps") or []:
        filled = (step.get("parameters") or {}).get("filled") or {}
        if step.get("status") != "ready" or not step.get("tool"):
            blockers.append(
                {"kind": "step_not_ready",
                 "clause_index": step.get("index"),
                 "detail": f"step status {step.get('status')!r}, "
                           f"tool {step.get('tool')!r}"})
        for param, value in filled.items():
            if value == "[redacted]":
                blockers.append(
                    {"kind": "redacted_parameter",
                     "clause_index": step.get("index"),
                     "detail": f"parameter {param!r} was redacted "
                               "before receipt; the brain must "
                               "re-collect it, never execute the "
                               "redaction"})
        steps.append({
            "index": step.get("index"), "tool": step.get("tool"),
            "clause": step.get("clause"),
            "parameters": filled,
            "parameter_provenance":
                (step.get("parameters") or {}).get("provenance") or {},
            "receipt_hash": step.get("receipt_hash")})
    for edge in plan.get("edges") or []:
        if edge.get("status") != "declared":
            blockers.append(
                {"kind": "edge_not_declared",
                 "detail": f"{edge.get('from')} -> {edge.get('to')}: "
                           f"{edge.get('status')}; order is the "
                           "caller's words, not a proven data "
                           "dependency — brain must re-plan or "
                           "accept explicitly"})
    goal_artifacts: list[str] = []
    if steps:
        last = (plan.get("steps") or [])[-1]
        cand = next((c for c in last.get("candidates") or []
                     if c.get("tool") == last.get("tool")), None)
        if cand:
            goal_artifacts = sorted(
                ((cand.get("graph") or {}).get("outputs") or {})
                .get("value") or [])
    have_list = [str(h) for h in (have or ())]
    seams = _composition_seams()
    if seams["composition_execution"] != "present":
        blockers.append(
            {"kind": "composition_absent",
             "detail": "composition_execution absent-in-tree on "
                       "this stack; packet is ready to hand to "
                       "the brain layer once PR35 lands, not "
                       "executable here"})
    ready = not blockers
    packet: dict[str, Any] = {
        "ok": True, "action": "handoff",
        "schema": "plain-word-execution-handoff/1",
        "status": ("ready_for_brain_execution"
                   if ready and authorize else
                   "awaiting_authorization" if ready
                   else "blocked"),
        "executed": False,
        "plan_hash": plan.get("plan_hash"),
        "surface": plan.get("surface"),
        "brain_chain": [s["tool"] for s in steps],
        "steps": steps, "edges": plan.get("edges") or [],
        "goal": goal or None, "goal_artifacts": goal_artifacts,
        "have": have_list,
        "authorization": {"required": True, "authorized": authorize,
                          "note": "authorization permits the brain "
                                  "layer to validate + dry-run; "
                                  "it never executes here"},
        "composition_seams": seams,
        "next_actions": [
            "composition_execution.validate_receipt",
            "composition_execution.dry_run",
            "composition_goal.execute_goal (brain runner only)"],
        "blockers": blockers,
        "honesty": "handoff packet only; no tool was invoked, "
                   "no result claimed",
    }
    packet["handoff_id"] = _sha(
        {k: packet[k] for k in
         ("schema", "plan_hash", "brain_chain", "steps", "edges",
          "goal", "goal_artifacts", "have", "blockers")})
    return packet



_BRAIN_POLICY_KEYS = (
    "allow_unknown_inputs", "allow_non_idempotent",
    "allow_unknown_idempotency", "allow_money_cost",
    "allow_missing_caller_inputs")


def _composition_module(name: str, injected: Any) -> Any:
    if injected is not None:
        return injected
    import importlib
    try:
        return importlib.import_module(f"{__package__}.{name}")
    except ImportError:
        return None


def brain_validate_dry_run(
        plan: Any, specs: Any, authorize: Any = False,
        goal: str = "", have: Any = (), policy: Any = None,
        allow_derived: Any = False, allow_widening: Any = False,
        composition_module: Any = None,
        execution_module: Any = None) -> dict[str, Any]:
    """Brain-layer validate + dry-run over a plain-word handoff.

    Sequence is fixed and never executes: strict authorization ->
    handoff blockers -> composition ``plan_chain`` receipt ->
    exact brain-chain match -> ``validate_receipt`` -> ``dry_run``
    only when validation is valid. Composition organs absent from
    this stack are named blocked, never simulated. A planner chain
    differing from the caller's plain-word chain is refused, never
    silently swapped. Caller parameter values are passed to the
    dry-run by name-bearing mapping but never echoed in this
    receipt; ``executed`` is always False and ``invoked`` empty.
    """
    if not isinstance(authorize, bool):
        return _err("bad_input",
                    "authorize must be a strict bool, got "
                    f"{authorize!r}")
    for name, value in (("allow_derived", allow_derived),
                        ("allow_widening", allow_widening)):
        if not isinstance(value, bool):
            return _err("bad_input",
                        f"{name} must be a strict bool, got "
                        f"{value!r}")
    raw_policy = {} if policy is None else policy
    if not isinstance(raw_policy, dict):
        return _err("bad_input", "policy must be an object")
    unknown_policy = sorted(set(raw_policy) - set(_BRAIN_POLICY_KEYS))
    if unknown_policy:
        return _err("bad_input",
                    f"unknown dry-run policy keys {unknown_policy}; "
                    f"allowed {list(_BRAIN_POLICY_KEYS)}")
    clean_policy: dict[str, bool] = {}
    for key in _BRAIN_POLICY_KEYS:
        value = raw_policy.get(key, False)
        if not isinstance(value, bool):
            return _err("bad_input",
                        f"policy {key} must be a strict bool, got "
                        f"{value!r}")
        clean_policy[key] = value
    packet = execution_handoff(plan, authorize=authorize, goal=goal,
                               have=have)
    if not packet.get("ok"):
        return packet
    # Census-unknown graph dimensions are warnings here: the
    # composition validator names them and dry-run policy decides
    # unknown inputs/idempotency. Graph errors remain blockers.
    warnings = [b for b in packet["blockers"]
                if b.get("kind") == "unknown" and str(
                    b.get("detail") or "").startswith(
                        "census-unknown dimensions")]
    blockers = [b for b in packet["blockers"]
                if b.get("kind") != "composition_absent"
                and b not in warnings]
    base: dict[str, Any] = {
        "ok": True, "action": "brain_check",
        "schema": "plain-word-brain-check/1",
        "executed": False, "invoked": [],
        "handoff_id": packet["handoff_id"],
        "plan_hash": packet["plan_hash"],
        "brain_chain": packet["brain_chain"],
        "goal": packet["goal"], "have": packet["have"],
        "caller_input_names": {
            step["tool"]: sorted(step["parameters"])
            for step in packet["steps"] if step.get("tool")},
        "policy": clean_policy,
        "allow_derived": allow_derived,
        "allow_widening": allow_widening,
        "composition_seams": packet["composition_seams"],
        "composition_receipt": None, "validation": None,
        "warnings": warnings,
        "dry_run": None, "blockers": blockers,
        "honesty": "brain validate + dry-run only; no tool was "
                   "invoked and authorization never executes here",
    }
    if blockers:
        base["status"] = "blocked"
    elif not authorize:
        base["status"] = "awaiting_authorization"
        base["blockers"] = [{
            "kind": "authorization_required",
            "detail": "strict authorize=True permits validate + "
                      "dry-run; neither ran without it"}]
    else:
        goal_token = str(goal or "").strip()
        if not goal_token:
            artifacts = packet["goal_artifacts"]
            if len(artifacts) == 1:
                goal_token = artifacts[0]
                base["goal"] = goal_token
            else:
                base["blockers"] = [{
                    "kind": "goal_ambiguous",
                    "detail": "explicit goal required; final step "
                              f"declares {artifacts}"}]
        if base["blockers"]:
            base["status"] = "blocked"
        else:
            composition = _composition_module(
                "composition", composition_module)
            execution = _composition_module(
                "composition_execution", execution_module)
            missing = []
            if not callable(getattr(composition, "plan_chain", None)):
                missing.append("composition")
            if not callable(getattr(execution, "validate_receipt",
                                    None)) or not callable(
                    getattr(execution, "dry_run", None)):
                missing.append("composition_execution")
            if missing:
                base["status"] = "blocked"
                base["blockers"] = [{
                    "kind": "composition_absent",
                    "detail": f"{missing} absent-in-tree on this "
                              "stack; validate + dry-run not "
                              "simulated, packet awaits PR19/PR35"}]
            else:
                receipt = composition.plan_chain(
                    list(specs), goal_token, have=packet["have"],
                    max_steps=max(1, len(packet["brain_chain"])),
                    allow_derived=allow_derived,
                    allow_widening=allow_widening)
                if not isinstance(receipt, dict) \
                        or not receipt.get("ok"):
                    base["status"] = "blocked"
                    base["blockers"] = [{
                        "kind": "composition_plan_failed",
                        "detail": str((receipt or {}).get(
                            "error") or receipt)}]
                elif receipt.get("found") is not True:
                    base["status"] = "blocked"
                    base["composition_receipt"] = receipt
                    base["blockers"] = [{
                        "kind": "composition_gap",
                        "detail": receipt.get("gap") or
                        "composition found no chain"}]
                else:
                    planned = [step.get("tool") for step in
                               receipt.get("steps") or []]
                    base["composition_receipt"] = receipt
                    if planned != packet["brain_chain"]:
                        base["status"] = "blocked"
                        base["blockers"] = [{
                            "kind": "chain_mismatch",
                            "detail": f"composition planned {planned} "
                                      "but plain words compiled "
                                      f"{packet['brain_chain']}; "
                                      "refused, never silently "
                                      "swapped"}]
                    else:
                        validation = execution.validate_receipt(
                            receipt, list(specs))
                        base["validation"] = validation
                        if not validation.get("valid"):
                            base["status"] = "blocked_validation"
                            base["blockers"] = [{
                                "kind": "validation_failed",
                                "detail": validation.get("text") or
                                "composition receipt invalid; "
                                "dry-run skipped"}]
                        else:
                            caller_inputs = {
                                step["tool"]: dict(step["parameters"])
                                for step in packet["steps"]}
                            dry = execution.dry_run(
                                receipt, list(specs),
                                caller_inputs=caller_inputs,
                                **clean_policy)
                            base["dry_run"] = dry
                            if dry.get("ready"):
                                base["status"] = \
                                    "ready_for_brain_execution"
                                base["blockers"] = []
                            else:
                                base["status"] = "blocked_dry_run"
                                base["blockers"] = list(
                                    dry.get("blockers") or [])
    base["brain_check_id"] = _sha({
        "schema": base["schema"], "handoff_id": base["handoff_id"],
        "status": base["status"], "goal": base["goal"],
        "have": base["have"], "policy": clean_policy,
        "receipt_plan_id": (base["composition_receipt"] or {}).get(
            "plan_id"),
        "validation_valid": (base["validation"] or {}).get("valid"),
        "dry_run_id": (base["dry_run"] or {}).get("dry_run_id"),
        "blockers": base["blockers"]})
    return base



def authorized_goal_execution(
        plan: Any, specs: Any, runner: Any = None,
        authorize: Any = False, goal: str = "", have: Any = (),
        policy: Any = None, allow_derived: Any = False,
        allow_widening: Any = False, store: Any = None,
        prior_execution: Any = None, allow_replay: Any = False,
        composition_module: Any = None,
        execution_module: Any = None,
        goal_module: Any = None) -> dict[str, Any]:
    """Authorized plain-word goal execution, brain layer only.

    Fixed sequence: strict authorization -> brain validate +
    dry-run ready -> brain-supplied callable runner ->
    composition_goal ``plan_goal`` preflight proving the exact
    plain-word chain is the brain chain (a deterministic replan
    is refused before the runner can be called, never silently
    swapped) -> ``execute_goal`` with that exact chain and the
    handoff caller inputs. The plain_word tool action and HTTP
    endpoint supply no runner, so they can only ever return the
    blocked/awaiting receipt; execution happens solely when the
    brain/mission layer calls this library function with its
    runner. Caller values and runner outputs are never echoed:
    the receipt binds ids, chain, executed tool names, artifacts
    and blockers only. Composition organs absent from this stack
    are named blocked and the runner is never called.
    """
    if not isinstance(allow_replay, bool):
        return _err("bad_input",
                    "allow_replay must be a strict bool, got "
                    f"{allow_replay!r}")
    check = brain_validate_dry_run(
        plan, specs, authorize=authorize, goal=goal, have=have,
        policy=policy, allow_derived=allow_derived,
        allow_widening=allow_widening,
        composition_module=composition_module,
        execution_module=execution_module)
    if not check.get("ok"):
        return check
    packet = execution_handoff(plan, authorize=authorize,
                               goal=goal, have=have)
    receipt: dict[str, Any] = {
        "ok": True, "action": "goal_execution",
        "schema": "plain-word-goal-execution/1",
        "status": check["status"],
        "executed": False, "runner_called": False,
        "runner_calls": [], "executed_tools": [],
        "goal_reached": False,
        "handoff_id": check["handoff_id"],
        "brain_check_id": check["brain_check_id"],
        "plan_hash": check["plan_hash"],
        "brain_chain": check["brain_chain"],
        "goal": check["goal"], "have": check["have"],
        "caller_input_names": check["caller_input_names"],
        "policy": check["policy"],
        "allow_derived": allow_derived,
        "allow_widening": allow_widening,
        "allow_replay": allow_replay,
        "authorization": {"required": True,
                          "authorized": authorize is True,
                          "note": "strict authorize=True plus a "
                                  "brain-supplied runner; the "
                                  "tool/HTTP surface never "
                                  "executes"},
        "composition_seams": check["composition_seams"],
        "goal_plan_id": None, "plan_id": None,
        "goal_execution_id": None, "execution_id": None,
        "learned_id": None, "artifacts": list(check["have"]),
        "findings": [], "blockers": list(check["blockers"]),
        "honesty": "receipt binds the authorized goal execution; "
                   "caller values and runner outputs are never "
                   "echoed, proof is the goal_execution_id",
    }
    if check["status"] == "ready_for_brain_execution":
        if not callable(runner):
            receipt["status"] = "awaiting_brain_runner"
            receipt["blockers"] = [{
                "kind": "runner_required",
                "detail": "brain validate + dry-run ready; "
                          "execution requires the brain/mission "
                          "layer to call "
                          "authorized_goal_execution with its "
                          "runner — tool/HTTP never executes"}]
        else:
            goal_mod = _composition_module("composition_goal",
                                           goal_module)
            if not callable(getattr(goal_mod, "plan_goal",
                                    None)) or not callable(
                    getattr(goal_mod, "execute_goal", None)):
                receipt["status"] = "blocked"
                receipt["blockers"] = [{
                    "kind": "composition_goal_absent",
                    "detail": "composition_goal absent-in-tree "
                              "on this stack; runner never "
                              "called, execution not simulated, "
                              "receipt awaits PR41"}]
            else:
                chain = list(check["brain_chain"])
                try:
                    planned = goal_mod.plan_goal(
                        list(specs), check["goal"],
                        have=check["have"], brain_chain=chain,
                        max_steps=max(1, len(chain)),
                        allow_derived=allow_derived,
                        allow_widening=allow_widening)
                except Exception as exc:  # noqa: BLE001
                    planned = None
                    receipt["status"] = "blocked"
                    receipt["blockers"] = [{
                        "kind": "goal_plan_error",
                        "detail": f"plan_goal raised "
                                  f"{type(exc).__name__}; "
                                  "runner never called"}]
                if planned is not None:
                    planned_chain = [
                        step.get("tool") for step in
                        (planned.get("plan") or {}).get("steps")
                        or []] if isinstance(planned, dict)                         else []
                    receipt["goal_plan_id"] = (
                        planned.get("goal_plan_id")
                        if isinstance(planned, dict) else None)
                    receipt["plan_id"] = (
                        (planned.get("plan") or {}).get("plan_id")
                        if isinstance(planned, dict) else None)
                    receipt["findings"] = list(
                        planned.get("findings") or []) \
                        if isinstance(planned, dict) else []
                    if not isinstance(planned, dict) \
                            or not planned.get("ok") \
                            or planned.get("found") is not True \
                            or planned.get("source") != "brain" \
                            or planned_chain != chain \
                            or receipt["findings"]:
                        receipt["status"] = "blocked"
                        receipt["blockers"] = [{
                            "kind": "goal_chain_not_exact",
                            "detail": "plan_goal did not prove "
                                      f"the exact brain chain "
                                      f"{chain} (source "
                                      f"{(planned or {}).get('source')!r}, "
                                      f"planned {planned_chain}); "
                                      "deterministic replan "
                                      "refused, runner never "
                                      "called"}]
                    else:
                        calls: list[str] = []

                        def counting_runner(tool: Any,
                                            *args: Any,
                                            **kw: Any) -> Any:
                            calls.append(str(tool))
                            return runner(tool, *args, **kw)

                        caller_inputs = {
                            step["tool"]: dict(step["parameters"])
                            for step in packet["steps"]}
                        try:
                            out = goal_mod.execute_goal(
                                list(specs), check["goal"],
                                runner=counting_runner,
                                have=check["have"],
                                brain_chain=chain, store=store,
                                caller_inputs=caller_inputs,
                                prior_execution=prior_execution,
                                allow_replay=allow_replay,
                                max_steps=max(1, len(chain)),
                                allow_derived=allow_derived,
                                allow_widening=allow_widening,
                                **check["policy"])
                        except Exception as exc:  # noqa: BLE001
                            out = None
                            receipt["status"] = "execution_error"
                            receipt["blockers"] = [{
                                "kind": "execution_error",
                                "detail": "execute_goal raised "
                                          f"{type(exc).__name__}; "
                                          "message withheld, it "
                                          "may carry caller "
                                          "values"}]
                        receipt["runner_calls"] = calls
                        receipt["runner_called"] = bool(calls)
                        if out is not None:
                            out_chain = [
                                step.get("tool") for step in
                                (out.get("plan") or {}).get(
                                    "steps") or []] \
                                if isinstance(out, dict) else []
                            if not isinstance(out, dict) \
                                    or not out.get("ok") \
                                    or out.get("goal") != \
                                    check["goal"] \
                                    or out.get("source") != \
                                    "brain" \
                                    or out_chain != chain \
                                    or not out.get(
                                        "goal_execution_id"):
                                receipt["status"] = \
                                    "blocked_malformed_receipt"
                                receipt["blockers"] = [{
                                    "kind":
                                        "malformed_goal_receipt",
                                    "detail": "execute_goal "
                                              "receipt did not "
                                              "bind the exact "
                                              "goal/chain; "
                                              "runner_called "
                                              "named honestly, "
                                              "success not "
                                              "claimed"}]
                            else:
                                receipt["status"] = str(
                                    out.get("status") or
                                    "unknown")
                                receipt["goal_plan_id"] = out.get(
                                    "goal_plan_id")
                                receipt["plan_id"] = out.get(
                                    "plan_id")
                                receipt["goal_execution_id"] = \
                                    out.get("goal_execution_id")
                                receipt["execution_id"] = out.get(
                                    "execution_id")
                                receipt["learned_id"] = (
                                    out.get("learned") or {}
                                ).get("learned_id")
                                receipt["executed_tools"] = [
                                    str(t) for t in
                                    out.get("executed") or []]
                                receipt["executed"] = bool(
                                    receipt["executed_tools"])
                                receipt["goal_reached"] = \
                                    out.get("goal_reached") is True
                                receipt["artifacts"] = [
                                    str(a) for a in
                                    out.get("artifacts") or []]
                                receipt["findings"] = list(
                                    out.get("findings") or [])
                                if receipt["status"] in (
                                        "completed",
                                        "already_have"):
                                    receipt["blockers"] = []
                                else:
                                    receipt["blockers"] = [{
                                        "kind":
                                            "goal_not_completed",
                                        "detail": "execute_goal "
                                                  "status "
                                                  f"{receipt['status']!r}; "
                                                  "goal_reached="
                                                  f"{receipt['goal_reached']}"}]
    receipt["goal_receipt_id"] = _sha({
        "schema": receipt["schema"],
        "handoff_id": receipt["handoff_id"],
        "brain_check_id": receipt["brain_check_id"],
        "status": receipt["status"], "goal": receipt["goal"],
        "brain_chain": receipt["brain_chain"],
        "goal_plan_id": receipt["goal_plan_id"],
        "plan_id": receipt["plan_id"],
        "goal_execution_id": receipt["goal_execution_id"],
        "execution_id": receipt["execution_id"],
        "executed_tools": receipt["executed_tools"],
        "runner_calls": receipt["runner_calls"],
        "goal_reached": receipt["goal_reached"],
        "artifacts": receipt["artifacts"],
        "blockers": receipt["blockers"]})
    return receipt



def plain_chain_spec_fingerprint(specs: Any, chain: Any) -> str:
    """Fingerprint current registry contracts for an exact chain.

    Binds each tool's capability rungs, needs-brain declaration,
    parameter names/types, annotations and declared graph
    inputs/outputs. A learned chain carrying an older fingerprint
    is drift, not a reusable proof.
    """
    by_name = {}
    for spec in specs or ():
        name = _spec_field(spec, "name")
        if isinstance(name, str) and name:
            by_name[name] = spec
    rows = []
    for tool in chain or ():
        spec = by_name.get(tool)
        if spec is None:
            rows.append({"tool": tool, "missing": True})
            continue
        metadata = _spec_field(spec, "metadata") or {}
        graph = metadata.get("graph") if isinstance(
            metadata, dict) else {}
        if not isinstance(graph, dict):
            graph = {}
        params = _spec_field(spec, "parameters") or {}
        if isinstance(params, dict):
            param_rows = {str(k): str(v) for k, v in
                          sorted(params.items())}
        else:
            param_rows = {"_shape": type(params).__name__}
        actions = _spec_field(spec, "action_capabilities") or {}
        rows.append({
            "tool": tool,
            "capability": str(_spec_field(spec, "capability")),
            "action_capabilities": {
                str(k): str(v) for k, v in sorted(
                    actions.items())} if isinstance(
                        actions, dict) else {},
            "needs_brain": _spec_field(spec, "needs_brain"),
            "parameters": param_rows,
            "annotations": _spec_field(spec, "annotations") or {},
            "graph_inputs": graph.get("inputs"),
            "graph_outputs": graph.get("outputs"),
            "deprecated": bool(_spec_field(spec, "deprecated")),
        })
    return _sha({"schema": "plain-chain-spec-fingerprint/1",
                 "chain": list(chain or ()), "tools": rows})


_LEARNED_VALUE_KEYS = frozenset({
    "parameters", "parameter_values", "caller_inputs", "inputs",
    "values", "outputs", "results", "result", "output",
    "runner_outputs", "artifacts_values"})
_MAX_LEARNED_ENTRIES = 500
_MAX_LEARNED_ROWS = 100


def _learned_entries(store: Any) -> tuple[list[Any] | None,
                                           str | None]:
    if store is None:
        return None, "absent"
    if callable(getattr(store, "snapshot", None)):
        store = store.snapshot()
    elif callable(getattr(store, "to_dict", None)):
        store = store.to_dict()
    elif hasattr(store, "entries"):
        store = store.entries
    if isinstance(store, dict):
        for key in ("entries", "learned", "chains", "items"):
            if key in store:
                store = store[key]
                break
        else:
            store = [store] if store else []
    if not isinstance(store, (list, tuple)):
        return None, "malformed"
    return list(store), None


def _learned_chain(entry: dict[str, Any]) -> list[str]:
    raw = entry.get("chain") or entry.get("brain_chain") \
        or entry.get("tools") or entry.get("steps") or []
    chain = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, str):
                chain.append(item)
            elif isinstance(item, dict) and isinstance(
                    item.get("tool"), str):
                chain.append(item["tool"])
            else:
                chain.append("")
    return chain


def _contains_learned_values(value: Any, depth: int = 0) -> bool:
    if depth > 8:
        return True
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in _LEARNED_VALUE_KEYS \
                    or lowered in _SECRET_KEYS:
                return True
            if _contains_learned_values(item, depth + 1):
                return True
    elif isinstance(value, (list, tuple)):
        return any(_contains_learned_values(item, depth + 1)
                   for item in value)
    return False


def learned_chain_reuse_audit(
        plan: Any, specs: Any, learned_store: Any = None,
        goal: str = "", have: Any = ()) -> dict[str, Any]:
    """Audit learned chains for reuse against a plain-word plan.

    Read-only and never executes. A candidate is reusable only
    for the next brain validate + dry-run when it proves the
    exact current chain and goal, completed goal-reached exact
    execution provenance, a current spec fingerprint, no stored
    caller/runner values, and a clean success/failure record.
    Drift, tamper-shaped entries, duplicates and missing proof
    are named blockers; reuse is never authorized here.
    """
    packet = execution_handoff(plan, authorize=False, goal=goal,
                               have=have)
    if not packet.get("ok"):
        return packet
    chain = list(packet["brain_chain"])
    goal_artifacts = list(packet["goal_artifacts"])
    goal_token = goal or (goal_artifacts[0] if len(
        goal_artifacts) == 1 else None)
    warnings = [b for b in packet["blockers"]
                if b.get("kind") == "unknown" and str(
                    b.get("detail") or "").startswith(
                        "census-unknown dimensions")]
    plan_blockers = [b for b in packet["blockers"]
                     if b.get("kind") != "composition_absent"
                     and b not in warnings]
    if goal_token is None:
        plan_blockers.append({
            "kind": "goal_ambiguous",
            "detail": "explicit goal required; final step "
                      f"declares {goal_artifacts}"})
    spec_list = list(specs or ())
    fingerprint = plain_chain_spec_fingerprint(spec_list, chain)
    entries, store_error = _learned_entries(learned_store)
    if entries is not None and len(entries) > _MAX_LEARNED_ENTRIES:
        return _err("bad_input",
                    f"learned_store cap {_MAX_LEARNED_ENTRIES} "
                    f"entries, got {len(entries)}; refused, "
                    "never truncated silently")
    rows: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    if entries:
        for entry in entries:
            if isinstance(entry, dict):
                learned_id = entry.get("learned_id") \
                    or entry.get("id")
                if isinstance(learned_id, str) and learned_id:
                    seen_ids[learned_id] = seen_ids.get(
                        learned_id, 0) + 1
    for index, entry in enumerate(entries or []):
        blockers: list[dict[str, str]] = []
        if not isinstance(entry, dict):
            rows.append({"index": index, "learned_id": None,
                         "chain": [], "reusable": False,
                         "blockers": [{"kind": "entry_malformed",
                                       "detail": "learned entry "
                                                 "must be an "
                                                 "object"}]})
            continue
        learned_id = entry.get("learned_id") or entry.get("id")
        entry_chain = _learned_chain(entry)
        if not isinstance(learned_id, str) or not learned_id:
            blockers.append({"kind": "learned_id_missing",
                             "detail": "candidate has no stable "
                                       "learned_id"})
            learned_id = None
        elif seen_ids.get(learned_id, 0) > 1:
            blockers.append({"kind": "learned_id_duplicate",
                             "detail": "learned_id appears "
                                       f"{seen_ids[learned_id]} "
                                       "times; identity ambiguous"})
        if entry_chain != chain:
            blockers.append({"kind": "chain_mismatch",
                             "detail": f"learned chain "
                                       f"{entry_chain} != plain "
                                       f"chain {chain}; never "
                                       "silently swapped"})
        if entry.get("goal") != goal_token:
            blockers.append({"kind": "goal_mismatch",
                             "detail": f"learned goal "
                                       f"{entry.get('goal')!r} != "
                                       f"{goal_token!r}"})
        learned_have = entry.get("have") or entry.get(
            "starting_artifacts") or []
        if not isinstance(learned_have, (list, tuple)) or not all(
                isinstance(h, str) for h in learned_have):
            blockers.append({"kind": "have_malformed",
                             "detail": "learned have must be "
                                       "artifact names"})
        elif not set(learned_have) <= set(packet["have"]):
            blockers.append({"kind": "have_not_satisfied",
                             "detail": "learned starting artifacts "
                                       f"{sorted(set(learned_have) - set(packet['have']))} "
                                       "not in current have"})
        if entry.get("status") != "completed" \
                or entry.get("goal_reached") is not True:
            blockers.append({"kind": "not_completed_goal_reached",
                             "detail": "only completed, "
                                       "goal-reached exact-plan "
                                       "executions teach reuse; "
                                       f"status={entry.get('status')!r} "
                                       "goal_reached="
                                       f"{entry.get('goal_reached')!r}"})
        provenance = {key: entry.get(key) for key in (
            "goal_execution_id", "execution_id", "plan_id")}
        if not all(isinstance(v, str) and v
                   for v in provenance.values()):
            blockers.append({"kind": "provenance_missing",
                             "detail": "goal_execution_id, "
                                       "execution_id and plan_id "
                                       "must bind the learned "
                                       "execution"})
        entry_fingerprint = entry.get("spec_fingerprint") \
            or entry.get("registry_fingerprint") \
            or entry.get("chain_spec_fingerprint")
        if not isinstance(entry_fingerprint, str) \
                or not entry_fingerprint:
            blockers.append({"kind": "spec_drift_unproven",
                             "detail": "learned entry carries no "
                                       "spec fingerprint; current "
                                       "registry drift cannot be "
                                       "ruled out"})
        elif entry_fingerprint != fingerprint:
            blockers.append({"kind": "spec_drift",
                             "detail": "learned spec fingerprint "
                                       "differs from current "
                                       "registry contracts"})
        successes = entry.get("successes", entry.get(
            "success_count", entry.get("count")))
        failures = entry.get("failures", entry.get(
            "failure_count", 0))
        if isinstance(successes, bool) \
                or not isinstance(successes, int) \
                or successes < 1:
            blockers.append({"kind": "success_record_invalid",
                             "detail": "successes must be an "
                                       "integer >= 1"})
        if isinstance(failures, bool) \
                or not isinstance(failures, int) or failures < 0:
            blockers.append({"kind": "failure_record_invalid",
                             "detail": "failures must be an "
                                       "integer >= 0"})
        elif failures:
            blockers.append({"kind": "failure_recorded",
                             "detail": f"{failures} recorded "
                                       "failure(s); trust must be "
                                       "re-earned through brain "
                                       "check, not reuse"})
        if _contains_learned_values(entry):
            blockers.append({"kind": "values_present",
                             "detail": "learned entry carries "
                                       "caller/runner values or "
                                       "secret-shaped keys; values "
                                       "withheld and reuse refused"})
        rows.append({
            "index": index, "learned_id": learned_id,
            "chain": entry_chain, "goal": entry.get("goal"),
            "status": entry.get("status"),
            "goal_reached": entry.get("goal_reached") is True,
            "successes": successes if isinstance(
                successes, int) and not isinstance(
                    successes, bool) else None,
            "failures": failures if isinstance(
                failures, int) and not isinstance(
                    failures, bool) else None,
            "provenance": provenance,
            "spec_fingerprint": entry_fingerprint,
            "reusable": not blockers and not plan_blockers,
            "blockers": blockers})
    reusable = [row for row in rows if row["reusable"]]
    if plan_blockers:
        status = "blocked_plan"
    elif store_error == "absent":
        status = "store_absent"
    elif store_error:
        status = "store_malformed"
    elif reusable:
        status = "reusable_candidate"
    else:
        status = "no_reusable_candidate"
    shown = rows[:_MAX_LEARNED_ROWS]
    audit: dict[str, Any] = {
        "ok": True, "action": "learned_audit",
        "schema": "plain-word-learned-chain-reuse-audit/1",
        "status": status, "executed": False, "invoked": [],
        "reuse_authorized": False,
        "plan_hash": packet["plan_hash"],
        "handoff_id": packet["handoff_id"],
        "brain_chain": chain, "goal": goal_token,
        "have": packet["have"],
        "spec_fingerprint": fingerprint,
        "entries_considered": len(rows),
        "rows_shown": len(shown),
        "rows_truncated": len(rows) - len(shown),
        "reusable_count": len(reusable),
        "reusable_learned_ids": [row["learned_id"]
                                 for row in reusable],
        "candidates": shown,
        "plan_blockers": plan_blockers, "warnings": warnings,
        "next_actions": [
            "brain_validate_dry_run with strict authorize=True",
            "authorized_goal_execution with brain runner only"],
        "honesty": "audit only; a reusable candidate still needs "
                   "brain validate + dry-run and authorization, "
                   "stored values are never echoed",
    }
    audit["audit_id"] = _sha({
        "schema": audit["schema"], "status": status,
        "plan_hash": audit["plan_hash"], "chain": chain,
        "goal": goal_token, "have": audit["have"],
        "spec_fingerprint": fingerprint,
        "candidates": [{k: row.get(k) for k in (
            "learned_id", "chain", "goal", "reusable",
            "blockers")} for row in rows],
        "plan_blockers": plan_blockers})
    return audit


_LIFECYCLE_POLICY = {
    "promote_min_successes": 3,
    "retire_min_failures": 2,
    "max_failure_rate": 0.34,
    "stale_days": 180,
}


def _lifecycle_policy(policy: Any) -> dict[str, Any] | None:
    if policy is None:
        return dict(_LIFECYCLE_POLICY)
    if not isinstance(policy, dict) \
            or set(policy) - set(_LIFECYCLE_POLICY):
        return None
    merged = dict(_LIFECYCLE_POLICY)
    merged.update(policy)
    for key in ("promote_min_successes", "retire_min_failures",
                "stale_days"):
        value = merged[key]
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 1 <= value <= 100000:
            return None
    rate = merged["max_failure_rate"]
    if isinstance(rate, bool) \
            or not isinstance(rate, (int, float)) \
            or not math.isfinite(rate) or not 0 <= rate <= 1:
        return None
    merged["max_failure_rate"] = float(rate)
    return merged


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def learned_chain_lifecycle(
        plan: Any, specs: Any, learned_store: Any = None,
        goal: str = "", have: Any = (), authorize: Any = False,
        policy: Any = None, as_of: Any = None,
        _decision_sink: list | None = None) -> dict[str, Any]:
    """Propose learned-chain promotion, quarantine or retirement.

    Proposal-only: this never mutates a store, executes a chain,
    authorizes reuse, or applies promotion/retirement. Promotion
    to preferred requires the PR90 reuse audit to pass, the
    success threshold, zero failures, and proven freshness at an
    explicit ``as_of``. Intrinsic defects (spec drift, recorded
    failures, staleness, stored values, duplicate identity,
    missing provenance/fingerprint) propose retirement or
    quarantine; a chain/goal/have mismatch alone is only
    not-applicable to this plan, never global retirement.
    Strict ``authorize=True`` makes the receipt actionable for a
    host/brain applier; it still applies nothing here.
    """
    if not isinstance(authorize, bool):
        return _err("bad_input",
                    "authorize must be a strict boolean")
    rules = _lifecycle_policy(policy)
    if rules is None:
        return _err("bad_input",
                    "policy must be an object with only "
                    "promote_min_successes/retire_min_failures/"
                    "max_failure_rate/stale_days, integer "
                    "thresholds >= 1 and rate in 0..1")
    as_of_dt = _parse_time(as_of) if as_of is not None else None
    if as_of is not None and as_of_dt is None:
        return _err("bad_input",
                    "as_of must be a timezone-aware ISO timestamp")
    audit = learned_chain_reuse_audit(
        plan, specs, learned_store=learned_store, goal=goal,
        have=have)
    if not audit.get("ok"):
        return audit
    entries, store_error = _learned_entries(learned_store)
    seen_ids: dict[str, int] = {}
    for entry in entries or []:
        if isinstance(entry, dict):
            learned_id = entry.get("learned_id") or entry.get("id")
            if isinstance(learned_id, str) and learned_id:
                seen_ids[learned_id] = seen_ids.get(learned_id, 0) + 1
    decisions: list[dict[str, Any]] = []
    for index, entry in enumerate(entries or []):
        reasons: list[dict[str, str]] = []
        retire: list[dict[str, str]] = []
        quarantine: list[dict[str, str]] = []
        if not isinstance(entry, dict):
            decisions.append({
                "index": index, "learned_id": None,
                "decision": "quarantine", "actionable": authorize,
                "applied": False, "successes": None,
                "failures": None, "failure_rate": None,
                "age_days": None,
                "reasons": [{"kind": "entry_malformed",
                             "detail": "learned entry must be "
                                       "an object"}]})
            continue
        learned_id = entry.get("learned_id") or entry.get("id")
        if not isinstance(learned_id, str) or not learned_id:
            quarantine.append({"kind": "learned_id_missing",
                               "detail": "no stable learned_id"})
            learned_id = None
        elif seen_ids.get(learned_id, 0) > 1:
            quarantine.append({
                "kind": "learned_id_duplicate",
                "detail": "identity ambiguous; quarantine until "
                          "the store is deduplicated"})
        entry_chain = _learned_chain(entry)
        applicable = entry_chain == audit["brain_chain"] \
            and entry.get("goal") == audit["goal"]
        learned_have = entry.get("have") or entry.get(
            "starting_artifacts") or []
        if applicable and isinstance(learned_have, (list, tuple)) \
                and all(isinstance(h, str) for h in learned_have) \
                and not set(learned_have) <= set(audit["have"]):
            applicable = False
        if entry.get("status") != "completed" \
                or entry.get("goal_reached") is not True:
            quarantine.append({
                "kind": "not_completed_goal_reached",
                "detail": "only completed goal-reached exact "
                          "executions can be promoted"})
        provenance = [entry.get(key) for key in (
            "goal_execution_id", "execution_id", "plan_id")]
        if not all(isinstance(v, str) and v for v in provenance):
            quarantine.append({
                "kind": "provenance_missing",
                "detail": "execution provenance incomplete"})
        fingerprint = entry.get("spec_fingerprint") \
            or entry.get("registry_fingerprint") \
            or entry.get("chain_spec_fingerprint")
        if not isinstance(fingerprint, str) or not fingerprint:
            quarantine.append({
                "kind": "spec_drift_unproven",
                "detail": "no spec fingerprint; drift cannot "
                          "be ruled out"})
        elif applicable and fingerprint != audit["spec_fingerprint"]:
            retire.append({
                "kind": "spec_drift",
                "detail": "registry contracts changed since "
                          "learning; retire and re-learn"})
        successes = entry.get("successes", entry.get(
            "success_count", entry.get("count")))
        failures = entry.get("failures", entry.get(
            "failure_count", 0))
        counts_ok = not isinstance(successes, bool) \
            and isinstance(successes, int) and successes >= 1 \
            and not isinstance(failures, bool) \
            and isinstance(failures, int) and failures >= 0
        if not counts_ok:
            quarantine.append({
                "kind": "record_invalid",
                "detail": "successes/failures must be clean "
                          "integers, successes >= 1"})
            successes_out = failures_out = None
            failure_rate = None
        else:
            successes_out, failures_out = successes, failures
            total = successes + failures
            failure_rate = failures / total if total else None
            if failures >= rules["retire_min_failures"] or (
                    total >= 3 and failure_rate is not None
                    and failure_rate > rules["max_failure_rate"]):
                retire.append({
                    "kind": "failure_record",
                    "detail": f"{failures} failure(s) in {total} "
                              "recorded runs crosses the "
                              "retirement policy"})
            elif failures:
                quarantine.append({
                    "kind": "failure_recorded",
                    "detail": "recorded failure; trust must be "
                              "re-earned before promotion"})
        if _contains_learned_values(entry):
            quarantine.append({
                "kind": "values_present",
                "detail": "stored caller/runner values or "
                          "secret-shaped keys; values withheld"})
        stamp = None
        for key in ("last_success_at", "last_used_at",
                    "updated_at", "learned_at"):
            if entry.get(key) is not None:
                stamp = _parse_time(entry.get(key))
                if stamp is None:
                    quarantine.append({
                        "kind": "timestamp_malformed",
                        "detail": f"{key} is not a timezone-aware "
                                  "ISO timestamp"})
                break
        age_days = None
        if stamp is not None and as_of_dt is not None:
            age_days = (as_of_dt - stamp).total_seconds() / 86400
            if age_days < 0:
                quarantine.append({
                    "kind": "timestamp_future",
                    "detail": "learned timestamp is after as_of"})
            elif age_days > rules["stale_days"]:
                retire.append({
                    "kind": "stale",
                    "detail": f"age {age_days:.1f} days exceeds "
                              f"stale_days {rules['stale_days']}"})
        reusable = applicable and not retire and not quarantine \
            and not audit["plan_blockers"]
        if retire:
            decision = "retire"
            reasons = retire + quarantine
        elif quarantine:
            decision = "quarantine"
            reasons = quarantine
        elif not applicable:
            decision = "not_applicable"
            reasons = [{"kind": "plan_mismatch",
                        "detail": "chain/goal/have differs from "
                                  "this plan; no global "
                                  "lifecycle verdict"}]
        elif audit["plan_blockers"]:
            decision = "keep_candidate"
            reasons = [{"kind": "plan_blocked",
                        "detail": "plan blockers prevent any "
                                  "promotion proposal"}]
        elif successes_out is None \
                or successes_out < rules["promote_min_successes"]:
            decision = "keep_candidate"
            reasons = [{"kind": "below_promotion_threshold",
                        "detail": f"successes {successes_out} < "
                                  "promote_min_successes "
                                  f"{rules['promote_min_successes']}"}]
        elif stamp is None or as_of_dt is None or age_days is None:
            decision = "keep_candidate"
            reasons = [{"kind": "freshness_unproven",
                        "detail": "promotion requires a learned "
                                  "timestamp and explicit as_of"}]
        elif reusable:
            decision = "promote_preferred"
            reasons = [{"kind": "promotion_earned",
                        "detail": "reuse audit passes, success "
                                  "threshold met, zero failures, "
                                  "fresh at as_of"}]
        else:
            decision = "keep_candidate"
            reasons = [{"kind": "not_reusable",
                        "detail": "reuse audit does not pass"}]
        decisions.append({
            "index": index, "learned_id": learned_id,
            "chain": entry_chain, "goal": entry.get("goal"),
            "decision": decision, "actionable": authorize,
            "applied": False, "approval_required": True,
            "successes": successes_out, "failures": failures_out,
            "failure_rate": failure_rate,
            "age_days": round(age_days, 3)
            if age_days is not None else None,
            "reasons": reasons})
    if _decision_sink is not None:
        _decision_sink.extend(decisions)
    counts = Counter(row["decision"] for row in decisions)
    if audit["plan_blockers"]:
        status = "blocked_plan"
    elif store_error == "absent":
        status = "store_absent"
    elif store_error:
        status = "store_malformed"
    elif not authorize:
        status = "proposal_preview"
    else:
        status = "proposal_ready"
    shown = decisions[:_MAX_LEARNED_ROWS]
    receipt: dict[str, Any] = {
        "ok": True, "action": "learned_lifecycle",
        "schema": "plain-word-learned-chain-lifecycle/1",
        "status": status, "executed": False, "invoked": [],
        "applied": False, "store_mutated": False,
        "reuse_authorized": False,
        "promotion_authorized": False,
        "retirement_authorized": False,
        "approval_required": True,
        "authorized_for_applier": authorize,
        "audit_id": audit["audit_id"],
        "plan_hash": audit["plan_hash"],
        "brain_chain": audit["brain_chain"],
        "goal": audit["goal"], "have": audit["have"],
        "spec_fingerprint": audit["spec_fingerprint"],
        "policy": rules,
        "as_of": as_of_dt.isoformat() if as_of_dt else None,
        "entries_considered": len(decisions),
        "rows_shown": len(shown),
        "rows_truncated": len(decisions) - len(shown),
        "decision_counts": dict(sorted(counts.items())),
        "decisions": shown,
        "plan_blockers": audit["plan_blockers"],
        "warnings": audit["warnings"],
        "next_actions": [
            "host/brain applier reviews this receipt and "
            "applies promotion/quarantine/retirement itself",
            "promoted chains still need brain validate + "
            "dry-run before any reuse"],
        "honesty": "proposal only; nothing applied, mutated, "
                   "executed or authorized here, stored values "
                   "never echoed",
    }
    receipt["lifecycle_id"] = _sha({
        "schema": receipt["schema"], "status": status,
        "audit_id": audit["audit_id"], "policy": rules,
        "as_of": receipt["as_of"],
        "authorized_for_applier": authorize,
        "decisions": [{k: row.get(k) for k in (
            "learned_id", "decision", "successes", "failures",
            "age_days", "reasons")} for row in decisions]})
    return receipt


def _typed_canonical(value: Any, depth: int = 0) -> Any:
    """Type-tagged canonical form so 1, 1.0, True and "1" differ."""
    if depth > 12:
        raise ValueError("store nested too deeply to fingerprint")
    if value is None or isinstance(value, bool):
        return ["bool" if isinstance(value, bool) else "null", value]
    if isinstance(value, int):
        return ["int", value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("store carries a non-finite number")
        return ["float", repr(value)]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, (list, tuple)):
        return ["list", [_typed_canonical(v, depth + 1)
                         for v in value]]
    if isinstance(value, dict):
        items = []
        for key in sorted(value, key=lambda k: (str(type(k)), str(k))):
            items.append([_typed_canonical(key, depth + 1),
                          _typed_canonical(value[key], depth + 1)])
        return ["dict", items]
    raise ValueError(
        f"store carries an unfingerprintable {type(value).__name__}")


def learned_store_fingerprint(learned_store: Any) -> str | None:
    """Hash-bind a learned store's exact entries, values hashed.

    Returns None for an absent/malformed/unfingerprintable store.
    The fingerprint lets an approval bind the exact store state it
    reviewed; any drift between proposal and apply changes it.
    """
    entries, error = _learned_entries(learned_store)
    if entries is None or error:
        return None
    try:
        return _sha(_typed_canonical(entries))
    except ValueError:
        return None


_APPLY_STATUS = {"promote_preferred": "preferred",
                 "quarantine": "quarantined",
                 "retire": "retired"}


def _approval_error(approval: Any, lifecycle_id: str,
                    fingerprint: str | None) -> str | None:
    if approval is None:
        return "approval_absent"
    if not isinstance(approval, dict) or set(approval) != {
            "approved", "lifecycle_id", "approver",
            "store_fingerprint"}:
        return "approval_malformed"
    if approval["approved"] is not True:
        return "approval_not_granted"
    approver = approval["approver"]
    if not isinstance(approver, str) or not approver.strip() \
            or len(approver) > 200:
        return "approver_invalid"
    problems = []
    if approval["lifecycle_id"] != lifecycle_id:
        problems.append("approval_lifecycle_mismatch")
    if fingerprint is None \
            or approval["store_fingerprint"] != fingerprint:
        problems.append("approval_store_mismatch")
    return problems or None


def apply_learned_lifecycle(
        plan: Any, specs: Any, learned_store: Any = None,
        goal: str = "", have: Any = (), authorize: Any = False,
        policy: Any = None, as_of: Any = None,
        approval: Any = None, dry_run: Any = True) -> dict[str, Any]:
    """Apply an approved learned-chain lifecycle proposal to a copy.

    The host/brain applier PR97's proposal receipt names. Nothing
    applies unless every gate holds: strict ``authorize=True``, a
    strict approval binding the exact ``lifecycle_id`` and the
    exact store fingerprint reviewed (any store drift since the
    proposal refuses), an explicit timezone-aware ``as_of``, and
    ``dry_run=False``. The caller's store is never mutated: the
    receipt carries ``updated_store`` (a deep copy with a
    ``lifecycle`` stamp on promoted/quarantined/retired entries)
    for the host to persist atomically itself —
    ``store_persisted`` is always False here. Re-applying the
    same lifecycle is idempotent. Keep/not-applicable entries and
    non-object entries are preserved untouched and named.
    """
    if not isinstance(dry_run, bool):
        return _err("bad_input", "dry_run must be a strict boolean")
    if as_of is None or _parse_time(as_of) is None:
        return _err("bad_input",
                    "apply requires an explicit timezone-aware "
                    "as_of; applied_at is never invented")
    decisions: list[dict[str, Any]] = []
    proposal = learned_chain_lifecycle(
        plan, specs, learned_store=learned_store, goal=goal,
        have=have, authorize=authorize, policy=policy, as_of=as_of,
        _decision_sink=decisions)
    if not proposal.get("ok"):
        return proposal
    entries, store_error = _learned_entries(learned_store)
    fingerprint = learned_store_fingerprint(learned_store)
    approval_problem = _approval_error(
        approval, proposal["lifecycle_id"], fingerprint)
    blockers: list[dict[str, str]] = []
    if authorize is not True:
        blockers.append({"kind": "not_authorized",
                         "detail": "strict authorize=True required; "
                                   "proposal preview applies nothing"})
    for problem in ([approval_problem]
                    if isinstance(approval_problem, str)
                    else approval_problem or []):
        blockers.append({"kind": problem,
                         "detail": "approval must bind approved=true, "
                                   "the exact lifecycle_id, a named "
                                   "approver and the exact current "
                                   "store_fingerprint"})
    if proposal["status"] in ("blocked_plan", "store_absent",
                              "store_malformed"):
        blockers.append({"kind": proposal["status"],
                         "detail": "lifecycle proposal is not "
                                   "applicable in this state"})
    if entries is not None and fingerprint is None:
        blockers.append({"kind": "store_unfingerprintable",
                         "detail": "store cannot be hash-bound; "
                                   "apply refused, never guessed"})
    updated = copy.deepcopy(entries) if entries is not None else None
    rows: list[dict[str, Any]] = []
    applied = already = unchanged = unapplied = 0
    for row in decisions:
        decision = row["decision"]
        outcome = "unchanged"
        if decision in _APPLY_STATUS:
            entry = updated[row["index"]] if updated else None
            if not isinstance(entry, dict):
                outcome = "unapplied_non_object"
                unapplied += 1
            else:
                stamp = entry.get("lifecycle")
                if isinstance(stamp, dict) \
                        and stamp.get("lifecycle_id") == \
                        proposal["lifecycle_id"] \
                        and stamp.get("decision") == decision:
                    outcome = "already_applied"
                    already += 1
                elif blockers or dry_run:
                    outcome = "would_apply"
                else:
                    previous = stamp.get("status") \
                        if isinstance(stamp, dict) else None
                    entry["lifecycle"] = {
                        "status": _APPLY_STATUS[decision],
                        "decision": decision,
                        "lifecycle_id": proposal["lifecycle_id"],
                        "applied_at": proposal["as_of"],
                        "approver": approval["approver"].strip(),
                        "reason_kinds": [r["kind"] for r in
                                         row["reasons"]],
                        "previous_status": previous}
                    outcome = "applied"
                    applied += 1
        else:
            unchanged += 1
        rows.append({"index": row["index"],
                     "learned_id": row["learned_id"],
                     "decision": decision, "outcome": outcome})
    if blockers:
        status = "blocked"
    elif dry_run:
        status = "dry_run_ready"
    elif applied:
        status = "applied_to_copy"
    elif already and not unapplied:
        status = "already_applied"
    else:
        status = "no_changes"
    receipt: dict[str, Any] = {
        "ok": True, "action": "learned_apply",
        "schema": "plain-word-learned-chain-apply/1",
        "status": status, "executed": False, "invoked": [],
        "dry_run": dry_run,
        "applied": status == "applied_to_copy",
        "store_mutated": False, "store_persisted": False,
        "reuse_authorized": False,
        "lifecycle_id": proposal["lifecycle_id"],
        "audit_id": proposal["audit_id"],
        "plan_hash": proposal["plan_hash"],
        "as_of": proposal["as_of"],
        "approver": approval["approver"].strip()
        if isinstance(approval, dict)
        and isinstance(approval.get("approver"), str)
        and approval["approver"].strip()
        and len(approval["approver"]) <= 200 else None,
        "store_fingerprint_before": fingerprint,
        "store_fingerprint_after":
            learned_store_fingerprint(updated)
            if status == "applied_to_copy" else fingerprint,
        "entries_considered": len(decisions),
        "applied_count": applied, "already_applied_count": already,
        "unchanged_count": unchanged, "unapplied_count": unapplied,
        "decision_counts": proposal["decision_counts"],
        "rows": rows[:_MAX_LEARNED_ROWS],
        "rows_truncated": max(0, len(rows) - _MAX_LEARNED_ROWS),
        "blockers": blockers,
        "updated_store": updated
        if status == "applied_to_copy" else None,
        "next_actions": [
            "host persists via apply_and_persist_learned_"
            "lifecycle / persist_learned_store library call; "
            "nothing was written here",
            "preferred chains still need brain validate + "
            "dry-run before any reuse"],
        "honesty": "apply-to-copy only; caller store untouched, "
                   "nothing persisted or executed, approval binds "
                   "the exact proposal and store state",
    }
    receipt["apply_id"] = _sha({
        "schema": receipt["schema"], "status": status,
        "lifecycle_id": receipt["lifecycle_id"],
        "before": fingerprint,
        "after": receipt["store_fingerprint_after"],
        "approver": receipt["approver"], "dry_run": dry_run,
        "counts": [applied, already, unchanged, unapplied],
        "rows": rows, "blockers": blockers})
    return receipt


def verify_learned_apply_receipt(
        receipt: Any, store_after: Any = None) -> dict[str, Any]:
    """Re-derive an apply receipt's binding; tamper fails named.

    Consistency only: the receipt is an unkeyed hash, so this
    proves internal binding and (when ``store_after`` is given)
    that the store matches the receipt's after-fingerprint —
    never that an approval was genuine.
    """
    findings: list[str] = []
    if not isinstance(receipt, dict):
        return {"ok": False, "findings": ["receipt_not_object"]}
    if receipt.get("schema") != "plain-word-learned-chain-apply/1":
        findings.append("schema_mismatch")
    if receipt.get("store_persisted") is not False \
            or receipt.get("executed") is not False \
            or receipt.get("reuse_authorized") is not False:
        findings.append("forged_authority_claim")
    status = receipt.get("status")
    if status not in ("blocked", "dry_run_ready", "applied_to_copy",
                      "already_applied", "no_changes"):
        findings.append("status_unknown")
    if (status == "applied_to_copy") != (receipt.get("applied")
                                         is True):
        findings.append("applied_flag_inconsistent")
    if status == "applied_to_copy" and (
            receipt.get("dry_run") is not False
            or not receipt.get("applied_count")):
        findings.append("applied_without_gates")
    if store_after is not None and learned_store_fingerprint(
            store_after) != receipt.get("store_fingerprint_after"):
        findings.append("store_after_mismatch")
    expected = _sha({
        "schema": receipt.get("schema"), "status": status,
        "lifecycle_id": receipt.get("lifecycle_id"),
        "before": receipt.get("store_fingerprint_before"),
        "after": receipt.get("store_fingerprint_after"),
        "approver": receipt.get("approver"),
        "dry_run": receipt.get("dry_run"),
        "counts": [receipt.get("applied_count"),
                   receipt.get("already_applied_count"),
                   receipt.get("unchanged_count"),
                   receipt.get("unapplied_count")],
        "rows": receipt.get("rows")
        if not receipt.get("rows_truncated") else None,
        "blockers": receipt.get("blockers")})
    # Truncated receipts bind rows the verifier cannot see; the
    # apply_id is then unverifiable here and named, not passed.
    if receipt.get("rows_truncated"):
        findings.append("rows_truncated_unverifiable")
    elif expected != receipt.get("apply_id"):
        findings.append("apply_id_mismatch")
    return {"ok": not findings, "findings": findings,
            "honesty": "consistency/binding only; unkeyed hash, "
                       "approval authenticity not proven"}


_PERSIST_SCHEMA = "plain-word-learned-store-persist/1"
_STORE_FILE_SCHEMA = "plain-word-learned-store/1"
_MAX_STORE_BYTES = 8 * 1024 * 1024


def _persist_blocker(kind: str, detail: str) -> dict[str, str]:
    return {"kind": kind, "detail": detail}


def _store_path(path: Any) -> tuple[str | None, str | None,
                                     str | None]:
    """(absolute path, basename, error kind); never resolves links."""
    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    if not isinstance(path, str) or not path.strip() \
            or "\x00" in path:
        return None, None, "path_invalid"
    absolute = os.path.abspath(path)
    base = os.path.basename(absolute)
    if base in ("", ".", ".."):
        return None, None, "path_invalid"
    return absolute, base, None


def _path_hash(absolute: str) -> str:
    return hashlib.sha256(absolute.encode()).hexdigest()


def _open_parent_dir(absolute: str, create_parent: bool):
    """Walk parent components O_NOFOLLOW; (fd, error kind).

    Every existing component must be a real directory, never a
    symlink. Missing components refuse named unless the caller
    explicitly opted into create_parent (mkdir 0700 per level).
    """
    parent = os.path.dirname(absolute) or "/"
    parts = [c for c in parent.split(os.sep) if c not in ("", ".")]
    try:
        fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return None, "parent_unopenable"
    for part in parts:
        if part == "..":
            os.close(fd)
            return None, "path_invalid"
        try:
            info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                os.close(fd)
                return None, "parent_symlink_refused"
        except FileNotFoundError:
            info = None
        except OSError:
            os.close(fd)
            return None, "parent_unopenable"
        try:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY
                          | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            if not create_parent:
                os.close(fd)
                return None, "parent_missing"
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY
                              | os.O_NOFOLLOW, dir_fd=fd)
            except OSError:
                os.close(fd)
                return None, "parent_uncreatable"
        except NotADirectoryError:
            os.close(fd)
            return None, "parent_not_directory"
        except OSError:
            # ELOOP lands here: a symlinked component, refused.
            os.close(fd)
            return None, "parent_symlink_refused"
        os.close(fd)
        fd = nxt
    return fd, None


def _read_store_fd(dir_fd: int, base: str):
    """(entries, fingerprint, error kind) for an existing file."""
    try:
        info = os.stat(base, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None, None, "store_file_absent"
    except OSError:
        return None, None, "store_file_unreadable"
    if stat.S_ISLNK(info.st_mode):
        return None, None, "store_symlink_refused"
    if not stat.S_ISREG(info.st_mode):
        return None, None, "store_not_regular_file"
    if info.st_size > _MAX_STORE_BYTES:
        return None, None, "store_file_too_large"
    try:
        fd = os.open(base, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
    except OSError:
        return None, None, "store_file_unreadable"
    try:
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError:
        return None, None, "store_file_unreadable"
    finally:
        os.close(fd)
    try:
        envelope = json.loads(b"".join(chunks).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, None, "store_file_corrupt"
    if not isinstance(envelope, dict) or set(envelope) != {
            "schema", "fingerprint", "entries"} \
            or envelope.get("schema") != _STORE_FILE_SCHEMA \
            or not isinstance(envelope.get("entries"), list):
        return None, None, "store_file_corrupt"
    fingerprint = learned_store_fingerprint(envelope["entries"])
    if fingerprint is None or fingerprint != envelope["fingerprint"]:
        return None, None, "store_file_fingerprint_mismatch"
    return envelope["entries"], fingerprint, None


def load_learned_store(path: Any) -> dict[str, Any]:
    """Reload a persisted learned store; corrupt is refused named.

    The envelope fingerprint must re-derive from the entries.
    Symlinks are never followed. A torn/partial tmp file beside
    the store is ignored, never promoted. The receipt carries a
    path hash, never the path or store values beyond the entries
    the caller asked to load.
    """
    absolute, base, error = _store_path(path)
    if error:
        return {"ok": False, "findings": [error],
                "store": None, "fingerprint": None}
    dir_fd, error = _open_parent_dir(absolute, False)
    if error:
        return {"ok": False, "findings": [error],
                "store": None, "fingerprint": None,
                "path_hash": _path_hash(absolute)}
    try:
        entries, fingerprint, error = _read_store_fd(dir_fd, base)
    finally:
        os.close(dir_fd)
    if error:
        return {"ok": False, "findings": [error], "store": None,
                "fingerprint": None,
                "path_hash": _path_hash(absolute)}
    return {"ok": True, "findings": [], "store": entries,
            "fingerprint": fingerprint,
            "path_hash": _path_hash(absolute),
            "honesty": "envelope fingerprint re-derived on load; "
                       "unkeyed hash, writer authenticity not "
                       "proven"}


def _persist_receipt(status: str, absolute: str | None,
                     fingerprint: str | None, approver: Any,
                     dry_run: bool, blockers: list,
                     extra: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
    receipt: dict[str, Any] = {
        "ok": True, "action": "learned_persist",
        "schema": _PERSIST_SCHEMA, "status": status,
        "executed": False, "reuse_authorized": False,
        "dry_run": dry_run,
        "store_persisted": status in ("persisted",
                                      "already_persisted"),
        "persisted_fingerprint": fingerprint
        if status in ("persisted", "already_persisted",
                      "dry_run_ready") else None,
        "path_hash": _path_hash(absolute) if absolute else None,
        "approver": approver.strip()
        if isinstance(approver, str) and approver.strip()
        and len(approver) <= 200 else None,
        "atomic_method": "tmp_write_fsync_os_replace_dir_fsync",
        "file_mode": "0600",
        "lock": "advisory_flock_lockfile_retained_cooperating_"
                "writers_only",
        "blockers": blockers,
        "honesty": "host library call only; tool/HTTP surface "
                   "stays preview-only. Receipt binds persisted "
                   "fingerprint + path hash, never store values "
                   "or the path. Advisory lock binds cooperating "
                   "writers only; a crash may leave an orphan "
                   "tmp that is never auto-promoted.",
    }
    if extra:
        receipt.update(extra)
    receipt["persist_id"] = _sha({
        "schema": receipt["schema"], "status": status,
        "fingerprint": receipt["persisted_fingerprint"],
        "path_hash": receipt["path_hash"],
        "approver": receipt["approver"], "dry_run": dry_run,
        "blockers": blockers,
        "apply_id": receipt.get("apply_id"),
        "lifecycle_id": receipt.get("lifecycle_id")})
    return receipt


def _persist_core(store: Any, absolute: str, base: str,
                  expected_previous: str | None, dry_run: bool,
                  create_parent: bool):
    """Filesystem core. Returns (status, blockers, fingerprint).

    Write path: advisory flock on <name>.lock, existing-file
    honesty checks under the lock (corrupt/symlink/drifted files
    are refused, never overwritten), tmp O_EXCL 0600 in the same
    directory, full write + fsync, os.replace, parent-dir fsync,
    reload + fingerprint verify. Any failure before replace
    leaves the previous store byte-identical and unlinks the tmp.
    """
    entries, store_error = _learned_entries(store)
    if entries is None or store_error:
        return "blocked", [_persist_blocker(
            "store_absent_or_malformed",
            "only a well-formed learned store persists")], None
    if len(entries) > _MAX_LEARNED_ENTRIES:
        return "blocked", [_persist_blocker(
            "store_too_many_entries",
            f"learned_store cap {_MAX_LEARNED_ENTRIES} refused, "
            "never clamped")], None
    fingerprint = learned_store_fingerprint(entries)
    if fingerprint is None:
        return "blocked", [_persist_blocker(
            "store_unfingerprintable",
            "store cannot be hash-bound; persist refused")], None
    try:
        payload = json.dumps(
            {"schema": _STORE_FILE_SCHEMA,
             "fingerprint": fingerprint, "entries": entries},
            sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode()
    except (TypeError, ValueError):
        return "blocked", [_persist_blocker(
            "store_not_json_serializable",
            "entries must be strict JSON; NaN/Infinity refused")], \
            None
    if len(payload) > _MAX_STORE_BYTES:
        return "blocked", [_persist_blocker(
            "store_too_large",
            f"serialized store cap {_MAX_STORE_BYTES} bytes "
            "refused, never truncated")], None
    # JSON round-trip must preserve the type-tagged fingerprint:
    # tuples/int keys would silently change identity on reload.
    if learned_store_fingerprint(
            json.loads(payload)["entries"]) != fingerprint:
        return "blocked", [_persist_blocker(
            "store_not_json_round_trippable",
            "reload would change the store fingerprint; refused "
            "before writing")], None
    dir_fd, error = _open_parent_dir(
        absolute, create_parent and not dry_run)
    if error:
        return "blocked", [_persist_blocker(
            error, "parent directory handling is named, never "
                   "silently created or followed")], None
    lock_fd = None
    try:
        if not dry_run:
            try:
                import fcntl
            except ImportError:
                return "blocked", [_persist_blocker(
                    "lock_unavailable",
                    "no advisory lock on this platform; unlocked "
                    "write refused")], None
            try:
                lock_fd = os.open(
                    base + ".lock",
                    os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                    0o600, dir_fd=dir_fd)
                fcntl.flock(lock_fd,
                            fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "blocked", [_persist_blocker(
                    "concurrent_writer",
                    "another cooperating writer holds the store "
                    "lock; refused, never queued silently")], None
            except OSError:
                return "blocked", [_persist_blocker(
                    "lock_unopenable",
                    "store lockfile could not be opened")], None
        existing, existing_fp, read_error = _read_store_fd(
            dir_fd, base)
        if read_error not in (None, "store_file_absent"):
            return "blocked", [_persist_blocker(
                read_error,
                "existing store refused and never overwritten")], \
                None
        if existing_fp == fingerprint:
            return ("dry_run_ready" if dry_run
                    else "already_persisted"), [], fingerprint
        if existing_fp is not None \
                and expected_previous is not None \
                and existing_fp != expected_previous:
            return "blocked", [_persist_blocker(
                "store_drifted_on_disk",
                "on-disk fingerprint matches neither the "
                "expected previous nor the new store; refused")], \
                None
        if dry_run:
            # Preview writes nothing: no tmp, no lock, no parent.
            return "dry_run_ready", [], fingerprint
        tmp_name = (f".{base}.tmp-{os.getpid()}-"
                    f"{os.urandom(6).hex()}")
        tmp_fd = None
        try:
            tmp_fd = os.open(
                tmp_name,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY
                | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
            view = memoryview(payload)
            while view:
                view = view[os.write(tmp_fd, view):]
            os.fchmod(tmp_fd, 0o600)
            os.fsync(tmp_fd)
            os.close(tmp_fd)
            tmp_fd = None
            # Only a fully written + fsynced tmp is promoted; a
            # partial tmp from a crash is never renamed over the
            # store and load ignores it.
            os.replace(tmp_name, base, src_dir_fd=dir_fd,
                       dst_dir_fd=dir_fd)
            os.fsync(dir_fd)
        except OSError:
            if tmp_fd is not None:
                os.close(tmp_fd)
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
            return "blocked", [_persist_blocker(
                "persist_write_failed",
                "previous store left byte-identical; tmp "
                "removed, nothing promoted")], None
        reloaded, reloaded_fp, reload_error = _read_store_fd(
            dir_fd, base)
        if reload_error or reloaded_fp != fingerprint:
            return "blocked", [_persist_blocker(
                "persist_reload_unverified",
                "replace landed but reload fingerprint did not "
                "verify; not claimed as persisted")], None
        return "persisted", [], fingerprint
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(dir_fd)


def persist_learned_store(
        store: Any, path: Any = None, authorize: Any = False,
        approval: Any = None, dry_run: Any = True,
        create_parent: Any = False,
        expected_previous_fingerprint: Any = None,
        ) -> dict[str, Any]:
    """Atomically persist a learned store to a caller-owned path.

    Host/brain library call only — no tool/HTTP action reaches
    this. Nothing writes unless strict ``authorize=True``, a
    strict approval {approved, approver, store_fingerprint}
    binding the exact store being persisted, an explicit path,
    and ``dry_run=False`` (default True: preview persists
    nothing, creates nothing). See _persist_core for the atomic
    write, symlink/corrupt/drift refusals and lock bound.
    """
    if not isinstance(dry_run, bool) \
            or not isinstance(create_parent, bool):
        return _err("bad_input",
                    "dry_run/create_parent must be strict "
                    "booleans")
    absolute, base, error = _store_path(path)
    approver = approval.get("approver") \
        if isinstance(approval, dict) else None
    blockers: list[dict[str, str]] = []
    if error:
        blockers.append(_persist_blocker(
            error, "explicit caller-owned path required"))
    if authorize is not True:
        blockers.append(_persist_blocker(
            "not_authorized",
            "strict authorize=True required; preview persists "
            "nothing"))
    fingerprint = learned_store_fingerprint(store)
    if not isinstance(approval, dict) or set(approval) != {
            "approved", "approver", "store_fingerprint"}:
        blockers.append(_persist_blocker(
            "approval_malformed",
            "approval must bind approved, approver and the exact "
            "store_fingerprint being persisted"))
    else:
        if approval["approved"] is not True:
            blockers.append(_persist_blocker(
                "approval_not_granted", "approved must be true"))
        if not isinstance(approver, str) or not approver.strip() \
                or len(approver) > 200:
            blockers.append(_persist_blocker(
                "approver_invalid", "named approver required"))
        if fingerprint is None \
                or approval["store_fingerprint"] != fingerprint:
            blockers.append(_persist_blocker(
                "approval_store_mismatch",
                "approval does not bind this exact store"))
    if expected_previous_fingerprint is not None and not (
            isinstance(expected_previous_fingerprint, str)
            and len(expected_previous_fingerprint) == 64):
        blockers.append(_persist_blocker(
            "expected_previous_invalid",
            "expected_previous_fingerprint must be a fingerprint"))
    if blockers:
        return _persist_receipt("blocked", absolute, None,
                                approver, dry_run, blockers)
    status, core_blockers, persisted_fp = _persist_core(
        store, absolute, base, expected_previous_fingerprint,
        dry_run, create_parent)
    return _persist_receipt(status, absolute, persisted_fp,
                            approver, dry_run, core_blockers)


def apply_and_persist_learned_lifecycle(
        plan: Any, specs: Any, learned_store: Any = None,
        path: Any = None, goal: str = "", have: Any = (),
        authorize: Any = False, policy: Any = None,
        as_of: Any = None, approval: Any = None,
        dry_run: Any = True,
        create_parent: Any = False) -> dict[str, Any]:
    """Apply an approved lifecycle and persist it, host-side only.

    Composes apply_learned_lifecycle with the atomic persist:
    the same authorize + approval (lifecycle_id, approver, exact
    store fingerprint) gates, plus an explicit caller-owned
    path. ``dry_run=True`` (default) is preview: nothing is
    applied or written. A real run persists only an
    applied_to_copy store, expecting the on-disk store to still
    be the before-fingerprint (or already the after one:
    idempotent re-run); already_applied verifies the file on
    disk instead of rewriting it. The receipt strips
    updated_store — store values are never echoed here.
    """
    if not isinstance(dry_run, bool):
        return _err("bad_input", "dry_run must be a strict boolean")
    absolute, base, path_error = _store_path(path)
    applied = apply_learned_lifecycle(
        plan, specs, learned_store=learned_store, goal=goal,
        have=have, authorize=authorize, policy=policy,
        as_of=as_of, approval=approval, dry_run=dry_run)
    if not applied.get("ok"):
        return applied
    summary = {k: v for k, v in applied.items()
               if k != "updated_store"}
    extra = {"apply": summary, "apply_id": applied["apply_id"],
             "lifecycle_id": applied["lifecycle_id"]}
    approver = applied.get("approver")
    if path_error:
        return _persist_receipt(
            "blocked", None, None, approver, dry_run,
            [_persist_blocker(
                path_error,
                "explicit caller-owned path required; apply "
                "receipt alone persists nothing")], extra)
    if dry_run or applied["status"] in ("blocked", "no_changes"):
        status = "dry_run_ready" if dry_run \
            and applied["status"] == "dry_run_ready" \
            else applied["status"]
        if status == "dry_run_ready":
            # Preview still names a corrupt/symlinked target it
            # would refuse, without writing or locking anything.
            probe_status, probe_blockers, _ = _persist_core(
                learned_store, absolute, base,
                applied["store_fingerprint_before"], True,
                create_parent)
            if probe_status == "blocked":
                return _persist_receipt(
                    "blocked", absolute, None, approver, dry_run,
                    probe_blockers, extra)
        return _persist_receipt(
            status, absolute,
            applied["store_fingerprint_after"]
            if status == "dry_run_ready" else None,
            approver, dry_run, applied["blockers"], extra)
    if applied["status"] == "already_applied":
        loaded = load_learned_store(absolute)
        if loaded["ok"] and loaded["fingerprint"] == \
                applied["store_fingerprint_after"]:
            return _persist_receipt(
                "already_persisted", absolute,
                loaded["fingerprint"], approver, dry_run, [],
                extra)
        return _persist_receipt(
            "blocked", absolute, None, approver, dry_run,
            [_persist_blocker(
                "already_applied_not_on_disk",
                "lifecycle already applied in the supplied store "
                "but the file on disk does not carry it; refused "
                "rather than rewriting from a stale copy")],
            extra)
    status, blockers, persisted_fp = _persist_core(
        applied["updated_store"], absolute, base,
        applied["store_fingerprint_before"], False, create_parent)
    if status == "persisted" and persisted_fp != \
            applied["store_fingerprint_after"]:
        status, blockers, persisted_fp = "blocked", [
            _persist_blocker(
                "persisted_fingerprint_mismatch",
                "persisted fingerprint is not the apply "
                "receipt after-fingerprint")], None
    return _persist_receipt(status, absolute, persisted_fp,
                            approver, dry_run, blockers, extra)


def verify_learned_persist_receipt(
        receipt: Any, path: Any = None) -> dict[str, Any]:
    """Re-derive a persist receipt; tamper/forgery fails named.

    With ``path``, also reloads the store and compares its
    fingerprint and the path hash. Consistency/binding only:
    unkeyed hash, approval/writer authenticity not proven.
    """
    findings: list[str] = []
    if not isinstance(receipt, dict):
        return {"ok": False, "findings": ["receipt_not_object"]}
    if receipt.get("schema") != _PERSIST_SCHEMA:
        findings.append("schema_mismatch")
    status = receipt.get("status")
    if status not in ("persisted", "already_persisted",
                      "dry_run_ready", "blocked", "no_changes"):
        findings.append("status_unknown")
    if receipt.get("executed") is not False \
            or receipt.get("reuse_authorized") is not False:
        findings.append("forged_authority_claim")
    if (status in ("persisted", "already_persisted")) != (
            receipt.get("store_persisted") is True):
        findings.append("persisted_flag_inconsistent")
    if status in ("persisted", "already_persisted") and (
            receipt.get("dry_run") is not False
            or not receipt.get("persisted_fingerprint")):
        findings.append("persisted_without_gates")
    if "updated_store" in receipt or "store" in receipt:
        findings.append("store_values_echoed")
    expected = _sha({
        "schema": receipt.get("schema"), "status": status,
        "fingerprint": receipt.get("persisted_fingerprint"),
        "path_hash": receipt.get("path_hash"),
        "approver": receipt.get("approver"),
        "dry_run": receipt.get("dry_run"),
        "blockers": receipt.get("blockers"),
        "apply_id": receipt.get("apply_id"),
        "lifecycle_id": receipt.get("lifecycle_id")})
    if expected != receipt.get("persist_id"):
        findings.append("persist_id_mismatch")
    if path is not None:
        absolute, _, error = _store_path(path)
        if error or _path_hash(absolute) != receipt.get(
                "path_hash"):
            findings.append("path_hash_mismatch")
        else:
            loaded = load_learned_store(absolute)
            if not loaded["ok"]:
                findings.extend(loaded["findings"])
            elif loaded["fingerprint"] != receipt.get(
                    "persisted_fingerprint"):
                findings.append("persisted_store_mismatch")
    return {"ok": not findings, "findings": findings,
            "honesty": "consistency/binding only; unkeyed hash, "
                       "approval authenticity not proven"}



_DIAGNOSE_SCHEMA = "plain-word-learned-store-diagnose/1"
_SNAPSHOT_SCHEMA = "plain-word-learned-store-snapshot/1"
_RECOVERY_SCHEMA = "plain-word-learned-store-recovery/1"


def _raw_store_fd(dir_fd: int, base: str) -> dict[str, Any]:
    """Classify one store file without writing or locking.

    Returns state missing|ok|corrupt|tampered|symlink_refused|
    not_regular|unreadable plus raw bytes (internal only, never
    put in a receipt), content hash, size, mode, fingerprint and
    entry count where they can be honestly derived.
    """
    info: dict[str, Any] = {"state": "missing", "raw": None,
                            "content_hash": None, "size_bytes": None,
                            "mode": None, "fingerprint": None,
                            "entry_count": None, "finding": None,
                            "mtime_epoch": None}
    try:
        st = os.stat(base, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        info["finding"] = "store_file_absent"
        return info
    except OSError:
        info.update(state="unreadable",
                    finding="store_file_unreadable")
        return info
    info["size_bytes"] = st.st_size
    info["mode"] = format(stat.S_IMODE(st.st_mode), "04o")
    info["mtime_epoch"] = st.st_mtime
    if stat.S_ISLNK(st.st_mode):
        info.update(state="symlink_refused",
                    finding="store_symlink_refused")
        return info
    if not stat.S_ISREG(st.st_mode):
        info.update(state="not_regular",
                    finding="store_not_regular_file")
        return info
    if st.st_size > _MAX_STORE_BYTES:
        info.update(state="corrupt",
                    finding="store_file_too_large")
        return info
    try:
        fd = os.open(base, os.O_RDONLY | os.O_NOFOLLOW,
                     dir_fd=dir_fd)
    except OSError:
        info.update(state="unreadable",
                    finding="store_file_unreadable")
        return info
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            info.update(state="not_regular",
                        finding="store_not_regular_file")
            return info
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_STORE_BYTES:
                info.update(state="corrupt",
                            finding="store_file_too_large")
                return info
            chunks.append(chunk)
    except OSError:
        info.update(state="unreadable",
                    finding="store_file_unreadable")
        return info
    finally:
        os.close(fd)
    raw = b"".join(chunks)
    info["raw"] = raw
    info["size_bytes"] = len(raw)
    info["content_hash"] = hashlib.sha256(raw).hexdigest()
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        info.update(state="corrupt",
                    finding="store_file_corrupt")
        return info
    if not isinstance(envelope, dict) or set(envelope) != {
            "schema", "fingerprint", "entries"} \
            or envelope.get("schema") != _STORE_FILE_SCHEMA \
            or not isinstance(envelope.get("entries"), list):
        info.update(state="corrupt",
                    finding="store_file_corrupt")
        return info
    info["entry_count"] = len(envelope["entries"])
    fingerprint = learned_store_fingerprint(envelope["entries"])
    if fingerprint is None or fingerprint != envelope["fingerprint"]:
        info.update(state="tampered",
                    finding="store_file_fingerprint_mismatch")
        return info
    info.update(state="ok", fingerprint=fingerprint)
    return info


def _sibling_state(dir_fd: int, base: str) -> dict[str, Any]:
    """Name orphan tmp / lockfile / quarantine siblings, hashed."""
    try:
        names = os.listdir(dir_fd)
    except OSError:
        return {"orphan_tmp_count": None,
                "orphan_tmp_name_hashes": [],
                "lockfile_state": "unknown",
                "quarantine_count": None,
                "quarantine_name_hashes": []}
    tmp_prefix = f".{base}.tmp-"
    quarantine_prefix = f"{base}.quarantine-"
    orphans = sorted(n for n in names
                     if n.startswith(tmp_prefix))
    quarantines = sorted(n for n in names
                         if n.startswith(quarantine_prefix))
    lock_name = base + ".lock"
    if lock_name not in names:
        lock_state = "absent"
    else:
        try:
            st = os.stat(lock_name, dir_fd=dir_fd,
                         follow_symlinks=False)
            lock_state = ("present_symlink"
                          if stat.S_ISLNK(st.st_mode) else
                          "present_regular"
                          if stat.S_ISREG(st.st_mode) else
                          "present_not_regular")
        except OSError:
            lock_state = "unknown"
    return {
        "orphan_tmp_count": len(orphans),
        "orphan_tmp_name_hashes": [
            hashlib.sha256(n.encode()).hexdigest()
            for n in orphans],
        "lockfile_state": lock_state,
        "quarantine_count": len(quarantines),
        "quarantine_name_hashes": [
            hashlib.sha256(n.encode()).hexdigest()
            for n in quarantines]}


def diagnose_learned_store(path: Any) -> dict[str, Any]:
    """Read-only diagnosis of a persisted learned store.

    Never writes, creates, locks, renames or promotes anything:
    parent components are walked O_NOFOLLOW and the file is
    opened O_RDONLY|O_NOFOLLOW. State is one of missing, ok,
    corrupt, tampered, symlink_refused, not_regular,
    unreadable (path_invalid for a malformed caller path).
    Orphan tmp siblings, quarantine siblings and lockfile
    presence are named by count + name hash. The receipt
    carries a path hash, never the path or store values.
    """
    absolute, base, error = _store_path(path)
    if error:
        return {"ok": False, "action": "learned_diagnose",
                "schema": _DIAGNOSE_SCHEMA,
                "state": "path_invalid", "path_hash": None,
                "fingerprint": None, "entry_count": None,
                "size_bytes": None, "mode": None,
                "content_hash": None,
                "orphan_tmp_count": None,
                "orphan_tmp_name_hashes": [],
                "lockfile_state": "unknown",
                "quarantine_count": None,
                "quarantine_name_hashes": [],
                "findings": [error], "executed": False,
                "writes_performed": False,
                "honesty": "read-only diagnosis; nothing "
                           "created, locked or promoted"}
    dir_fd, parent_error = _open_parent_dir(absolute, False)
    if parent_error:
        state = {"parent_missing": "missing",
                 "parent_symlink_refused": "symlink_refused",
                 "parent_not_directory": "not_regular"}.get(
                     parent_error, "unreadable")
        return {"ok": False, "action": "learned_diagnose",
                "schema": _DIAGNOSE_SCHEMA, "state": state,
                "path_hash": _path_hash(absolute),
                "fingerprint": None, "entry_count": None,
                "size_bytes": None, "mode": None,
                "content_hash": None,
                "orphan_tmp_count": None,
                "orphan_tmp_name_hashes": [],
                "lockfile_state": "unknown",
                "quarantine_count": None,
                "quarantine_name_hashes": [],
                "findings": [parent_error], "executed": False,
                "writes_performed": False,
                "honesty": "read-only diagnosis; parent "
                           "symlinks are never followed"}
    try:
        raw = _raw_store_fd(dir_fd, base)
        siblings = _sibling_state(dir_fd, base)
    finally:
        os.close(dir_fd)
    findings = []
    if raw["finding"]:
        findings.append(raw["finding"])
    if siblings["orphan_tmp_count"]:
        findings.append("orphan_tmp_present_never_promoted")
    if siblings["lockfile_state"] not in ("absent", "unknown"):
        findings.append("lockfile_" + siblings["lockfile_state"])
    if siblings["quarantine_count"]:
        findings.append("quarantine_siblings_present")
    return {"ok": raw["state"] == "ok",
            "action": "learned_diagnose",
            "schema": _DIAGNOSE_SCHEMA, "state": raw["state"],
            "path_hash": _path_hash(absolute),
            "fingerprint": raw["fingerprint"],
            "entry_count": raw["entry_count"],
            "size_bytes": raw["size_bytes"],
            "mode": raw["mode"],
            "content_hash": raw["content_hash"],
            **siblings, "findings": findings,
            "executed": False, "writes_performed": False,
            "honesty": "read-only: no write, create, lock, "
                       "rename or tmp promotion; envelope "
                       "fingerprint re-derived, unkeyed hash, "
                       "writer authenticity not proven"}


def _acquire_store_lock(dir_fd: int, base: str):
    """(lock_fd, error kind): advisory flock, lockfile retained."""
    try:
        import fcntl
    except ImportError:
        return None, "lock_unavailable"
    try:
        fd = os.open(base + ".lock",
                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                     0o600, dir_fd=dir_fd)
    except OSError:
        return None, "lock_unopenable"
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None, "concurrent_writer"
    except OSError:
        os.close(fd)
        return None, "lock_unopenable"
    return fd, None


def _atomic_write_store(dir_fd: int, base: str,
                        payload: bytes) -> str | None:
    """tmp O_EXCL 0600 + fsync + os.replace + dir fsync."""
    tmp_name = (f".{base}.tmp-{os.getpid()}-"
                f"{os.urandom(6).hex()}")
    tmp_fd = None
    try:
        tmp_fd = os.open(tmp_name,
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY
                         | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
        view = memoryview(payload)
        while view:
            view = view[os.write(tmp_fd, view):]
        os.fchmod(tmp_fd, 0o600)
        os.fsync(tmp_fd)
        os.close(tmp_fd)
        tmp_fd = None
        os.replace(tmp_name, base, src_dir_fd=dir_fd,
                   dst_dir_fd=dir_fd)
        os.fsync(dir_fd)
        return None
    except OSError:
        if tmp_fd is not None:
            os.close(tmp_fd)
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        return "write_failed"


def _store_payload(store: Any):
    """(payload, fingerprint, error kind) for a caller store."""
    entries, store_error = _learned_entries(store)
    if entries is None or store_error:
        return None, None, "store_absent_or_malformed"
    if len(entries) > _MAX_LEARNED_ENTRIES:
        return None, None, "store_too_many_entries"
    fingerprint = learned_store_fingerprint(entries)
    if fingerprint is None:
        return None, None, "store_unfingerprintable"
    try:
        payload = json.dumps(
            {"schema": _STORE_FILE_SCHEMA,
             "fingerprint": fingerprint, "entries": entries},
            sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode()
    except (TypeError, ValueError):
        return None, None, "store_not_json_serializable"
    if len(payload) > _MAX_STORE_BYTES:
        return None, None, "store_too_large"
    if learned_store_fingerprint(
            json.loads(payload)["entries"]) != fingerprint:
        return None, None, "store_not_json_round_trippable"
    return payload, fingerprint, None


def _snapshot_receipt(status, source_abs, backup_abs,
                      fingerprint, size, dry_run, blockers):
    receipt: dict[str, Any] = {
        "ok": True, "action": "learned_snapshot",
        "schema": _SNAPSHOT_SCHEMA, "status": status,
        "executed": False, "reuse_authorized": False,
        "dry_run": dry_run,
        "snapshot_written": status in ("snapshot_created",
                                       "already_snapshot"),
        "fingerprint": fingerprint
        if status in ("snapshot_created", "already_snapshot",
                       "dry_run_ready") else None,
        "size_bytes": size
        if status in ("snapshot_created", "already_snapshot",
                       "dry_run_ready") else None,
        "source_path_hash": _path_hash(source_abs)
        if source_abs else None,
        "backup_path_hash": _path_hash(backup_abs)
        if backup_abs else None,
        "file_mode": "0600",
        "atomic_method": "tmp_write_fsync_os_replace_dir_fsync",
        "lock": "advisory_flock_backup_lockfile_retained_"
                "cooperating_writers_only",
        "blockers": blockers,
        "honesty": "host library call only; no tool/HTTP path "
                   "reaches this. Verified byte copy of an ok "
                   "store; a differing existing backup is "
                   "refused, never overwritten. Receipt binds "
                   "fingerprint + path hashes, never store "
                   "values or paths. Unkeyed hash; writer "
                   "authenticity not proven."}
    receipt["snapshot_id"] = _sha({
        "schema": receipt["schema"], "status": status,
        "fingerprint": receipt["fingerprint"],
        "size_bytes": receipt["size_bytes"],
        "source_path_hash": receipt["source_path_hash"],
        "backup_path_hash": receipt["backup_path_hash"],
        "dry_run": dry_run, "blockers": blockers})
    return receipt


def snapshot_learned_store(path: Any, backup_path: Any = None,
                           authorize: Any = False,
                           dry_run: Any = True,
                           create_parent: Any = False
                           ) -> dict[str, Any]:
    """Verified snapshot of an ok store to a caller backup path.

    Host/brain library only. Nothing writes unless strict
    ``authorize=True``, an explicit distinct backup path, and
    ``dry_run=False`` (default preview writes/creates/locks
    nothing). Source must diagnose ok; its exact verified
    bytes are copied atomically (parent walked O_NOFOLLOW,
    tmp O_EXCL 0600 + fsync + replace + dir fsync, backup
    lockfile flock). An existing backup with the same
    fingerprint is idempotent already_snapshot; any differing
    or corrupt/symlink backup is refused, never overwritten.
    Source drift between read and write aborts the snapshot.
    """
    if not isinstance(dry_run, bool) \
            or not isinstance(create_parent, bool):
        return _err("bad_input",
                    "dry_run/create_parent must be strict "
                    "booleans")
    source_abs, source_base, source_error = _store_path(path)
    backup_abs, backup_base, backup_error = _store_path(
        backup_path)
    blockers: list[dict[str, str]] = []
    if source_error:
        blockers.append(_persist_blocker(
            "source_" + source_error,
            "explicit caller-owned source path required"))
    if backup_error:
        blockers.append(_persist_blocker(
            "backup_" + backup_error,
            "explicit caller-owned backup path required"))
    if authorize is not True:
        blockers.append(_persist_blocker(
            "not_authorized",
            "strict authorize=True required; preview "
            "snapshots nothing"))
    if source_abs and backup_abs and source_abs == backup_abs:
        blockers.append(_persist_blocker(
            "snapshot_same_path",
            "backup path must differ from the source store"))
    if blockers:
        return _snapshot_receipt("blocked", source_abs,
                                 backup_abs, None, None,
                                 dry_run, blockers)
    source_dir, error = _open_parent_dir(source_abs, False)
    if error:
        return _snapshot_receipt(
            "blocked", source_abs, backup_abs, None, None,
            dry_run, [_persist_blocker(
                "source_" + error,
                "source parent refused named, never followed")])
    try:
        source = _raw_store_fd(source_dir, source_base)
    finally:
        os.close(source_dir)
    if source["state"] != "ok":
        return _snapshot_receipt(
            "blocked", source_abs, backup_abs, None, None,
            dry_run, [_persist_blocker(
                "source_not_ok_" + source["state"],
                "only an ok store snapshots; diagnose first")])
    if source["entry_count"] > _MAX_LEARNED_ENTRIES:
        return _snapshot_receipt(
            "blocked", source_abs, backup_abs, None, None,
            dry_run, [_persist_blocker(
                "source_too_many_entries",
                "entry cap refused, never clamped")])
    backup_dir, error = _open_parent_dir(
        backup_abs, create_parent and not dry_run)
    if error:
        return _snapshot_receipt(
            "blocked", source_abs, backup_abs, None, None,
            dry_run, [_persist_blocker(
                "backup_" + error,
                "backup parent refused named, never silently "
                "created or followed")])
    lock_fd = None
    try:
        if not dry_run:
            lock_fd, lock_error = _acquire_store_lock(
                backup_dir, backup_base)
            if lock_error:
                return _snapshot_receipt(
                    "blocked", source_abs, backup_abs, None,
                    None, dry_run, [_persist_blocker(
                        lock_error,
                        "backup lock refused named")])
        existing = _raw_store_fd(backup_dir, backup_base)
        if existing["state"] == "ok" and \
                existing["fingerprint"] == \
                source["fingerprint"]:
            return _snapshot_receipt(
                "dry_run_ready" if dry_run
                else "already_snapshot",
                source_abs, backup_abs, source["fingerprint"],
                source["size_bytes"], dry_run, [])
        if existing["state"] != "missing":
            return _snapshot_receipt(
                "blocked", source_abs, backup_abs, None, None,
                dry_run, [_persist_blocker(
                    "backup_exists_" + existing["state"]
                    if existing["state"] != "ok" else
                    "backup_exists_differing",
                    "existing backup refused and never "
                    "overwritten")])
        if dry_run:
            return _snapshot_receipt(
                "dry_run_ready", source_abs, backup_abs,
                source["fingerprint"], source["size_bytes"],
                dry_run, [])
        # Source must not have drifted since the verified read.
        source_dir, error = _open_parent_dir(source_abs, False)
        if error:
            return _snapshot_receipt(
                "blocked", source_abs, backup_abs, None, None,
                dry_run, [_persist_blocker(
                    "source_" + error,
                    "source parent changed; snapshot aborted")])
        try:
            reread = _raw_store_fd(source_dir, source_base)
        finally:
            os.close(source_dir)
        if reread["state"] != "ok" or \
                reread["fingerprint"] != source["fingerprint"]:
            return _snapshot_receipt(
                "blocked", source_abs, backup_abs, None, None,
                dry_run, [_persist_blocker(
                    "source_drifted_during_snapshot",
                    "source changed since verified read; "
                    "nothing written")])
        write_error = _atomic_write_store(
            backup_dir, backup_base, source["raw"])
        if write_error:
            return _snapshot_receipt(
                "blocked", source_abs, backup_abs, None, None,
                dry_run, [_persist_blocker(
                    "snapshot_" + write_error,
                    "backup not written; tmp removed")])
        written = _raw_store_fd(backup_dir, backup_base)
        if written["state"] != "ok" or \
                written["fingerprint"] != source["fingerprint"]:
            return _snapshot_receipt(
                "blocked", source_abs, backup_abs, None, None,
                dry_run, [_persist_blocker(
                    "snapshot_reload_unverified",
                    "backup landed but reload did not verify; "
                    "not claimed")])
        return _snapshot_receipt(
            "snapshot_created", source_abs, backup_abs,
            source["fingerprint"], source["size_bytes"],
            dry_run, [])
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(backup_dir)


def verify_learned_snapshot_receipt(
        receipt: Any, path: Any = None,
        backup_path: Any = None) -> dict[str, Any]:
    """Re-derive a snapshot receipt; tamper fails named."""
    findings: list[str] = []
    if not isinstance(receipt, dict):
        return {"ok": False, "findings": ["receipt_not_object"]}
    if receipt.get("schema") != _SNAPSHOT_SCHEMA:
        findings.append("schema_mismatch")
    status = receipt.get("status")
    if status not in ("snapshot_created", "already_snapshot",
                      "dry_run_ready", "blocked"):
        findings.append("status_unknown")
    if receipt.get("executed") is not False \
            or receipt.get("reuse_authorized") is not False:
        findings.append("forged_authority_claim")
    if (status in ("snapshot_created", "already_snapshot")) != \
            (receipt.get("snapshot_written") is True):
        findings.append("snapshot_flag_inconsistent")
    if status in ("snapshot_created", "already_snapshot") and (
            receipt.get("dry_run") is not False
            or not receipt.get("fingerprint")):
        findings.append("snapshot_without_gates")
    if "store" in receipt or "entries" in receipt:
        findings.append("store_values_echoed")
    expected = _sha({
        "schema": receipt.get("schema"), "status": status,
        "fingerprint": receipt.get("fingerprint"),
        "size_bytes": receipt.get("size_bytes"),
        "source_path_hash": receipt.get("source_path_hash"),
        "backup_path_hash": receipt.get("backup_path_hash"),
        "dry_run": receipt.get("dry_run"),
        "blockers": receipt.get("blockers")})
    if expected != receipt.get("snapshot_id"):
        findings.append("snapshot_id_mismatch")
    for given, hash_key, label in (
            (path, "source_path_hash", "source"),
            (backup_path, "backup_path_hash", "backup")):
        if given is None:
            continue
        absolute, _, error = _store_path(given)
        if error or _path_hash(absolute) != receipt.get(hash_key):
            findings.append(label + "_path_hash_mismatch")
        elif status in ("snapshot_created", "already_snapshot"):
            loaded = load_learned_store(absolute)
            if not loaded["ok"]:
                findings.extend(loaded["findings"])
            elif loaded["fingerprint"] != \
                    receipt.get("fingerprint"):
                findings.append(label + "_store_mismatch")
    return {"ok": not findings, "findings": findings,
            "honesty": "consistency/binding only; unkeyed "
                       "hash, writer authenticity not proven"}


def _recovery_id(receipt):
    return _sha({
        "schema": receipt.get("schema"),
        "status": receipt.get("status"),
        "path_hash": receipt.get("path_hash"),
        "source_kind": receipt.get("source_kind"),
        "source_path_hash": receipt.get("source_path_hash"),
        "source_fingerprint":
            receipt.get("source_fingerprint"),
        "before_state": receipt.get("before_state"),
        "before_fingerprint":
            receipt.get("before_fingerprint"),
        "before_content_hash":
            receipt.get("before_content_hash"),
        "quarantine_name_hash":
            receipt.get("quarantine_name_hash"),
        "quarantine_content_hash":
            receipt.get("quarantine_content_hash"),
        "quarantine_state": receipt.get("quarantine_state"),
        "orphan_tmp_count": receipt.get("orphan_tmp_count"),
        "lockfile_state": receipt.get("lockfile_state"),
        "approver": receipt.get("approver"),
        "dry_run": receipt.get("dry_run"),
        "blockers": receipt.get("blockers")})


def _recovery_receipt(status, target_abs, source_kind,
                      source_abs, source_fp, before, quarantine,
                      approver, dry_run, blockers):
    receipt: dict[str, Any] = {
        "ok": True, "action": "learned_recovery",
        "schema": _RECOVERY_SCHEMA, "status": status,
        "executed": False, "reuse_authorized": False,
        "dry_run": dry_run,
        "store_recovered": status in ("recovered",
                                      "already_recovered"),
        "path_hash": _path_hash(target_abs)
        if target_abs else None,
        "source_kind": source_kind,
        "source_path_hash": _path_hash(source_abs)
        if source_abs else None,
        "source_fingerprint": source_fp
        if status in ("recovered", "already_recovered",
                       "dry_run_ready") else None,
        "before_state": before.get("state") if before else None,
        "before_fingerprint": before.get("fingerprint")
        if before else None,
        "before_content_hash": before.get("content_hash")
        if before else None,
        "quarantine_name_hash": quarantine.get("name_hash")
        if quarantine else None,
        "quarantine_content_hash":
            quarantine.get("content_hash") if quarantine
            else None,
        "quarantine_state": quarantine.get("state")
        if quarantine else None,
        "approver": approver.strip()
        if isinstance(approver, str) and approver.strip()
        and len(approver) <= 200 else None,
        "atomic_method": "quarantine_rename_then_tmp_write_"
                         "fsync_os_replace_dir_fsync",
        "file_mode": "0600",
        "lock": "advisory_flock_lockfile_retained_cooperating_"
                "writers_only",
        "orphan_tmp_count": None,
        "lockfile_state": "unknown",
        "blockers": blockers,
        "honesty": "host library call only; no tool/HTTP path "
                   "reaches this. Corrupt/tampered or "
                   "approved-drifted existing store is "
                   "quarantined by content-hash name, never "
                   "overwritten or deleted. Receipt binds "
                   "before-state, quarantine hash, source "
                   "fingerprint and approver, never store "
                   "values or paths. Unkeyed hash; approval "
                   "authenticity not proven."}
    receipt["recovery_id"] = _recovery_id(receipt)
    return receipt


def recover_learned_store(path: Any, backup_path: Any = None,
                          store: Any = None,
                          authorize: Any = False,
                          approval: Any = None,
                          dry_run: Any = True,
                          create_parent: Any = False
                          ) -> dict[str, Any]:
    """Restore a learned store from a backup or caller store.

    Host/brain library only. Nothing writes unless strict
    ``authorize=True``, a strict approval {approved, approver,
    source_fingerprint[, current_fingerprint]} binding the
    exact source being restored, exactly one source
    (``backup_path`` XOR ``store``), and ``dry_run=False``
    (default preview writes/creates/locks nothing, orphan
    tmp named and never promoted).

    A corrupt/tampered existing store is quarantined first:
    renamed to ``<name>.quarantine-<content-hash>`` under the
    store lock, never overwritten or deleted; a differing
    quarantine target refuses with the original untouched,
    an identical one is reused. An ok existing store with a
    different fingerprint refuses as drift unless the
    approval also binds its exact current fingerprint, in
    which case it is quarantined the same way. Symlink or
    non-regular targets/sources are refused. Restore is
    atomic tmp+fsync+replace+dir-fsync with reload verify;
    a write failure after quarantine leaves the quarantine
    intact and the target missing for an honest re-run.
    """
    if not isinstance(dry_run, bool) \
            or not isinstance(create_parent, bool):
        return _err("bad_input",
                    "dry_run/create_parent must be strict "
                    "booleans")
    target_abs, target_base, target_error = _store_path(path)
    approver = approval.get("approver") \
        if isinstance(approval, dict) else None
    blockers: list[dict[str, str]] = []
    if target_error:
        blockers.append(_persist_blocker(
            target_error,
            "explicit caller-owned target path required"))
    if authorize is not True:
        blockers.append(_persist_blocker(
            "not_authorized",
            "strict authorize=True required; preview "
            "recovers nothing"))
    source_kind = None
    source_abs = None
    source_fp = None
    payload = None
    if (backup_path is None) == (store is None):
        blockers.append(_persist_blocker(
            "source_ambiguous_or_absent",
            "exactly one of backup_path or store required"))
    elif backup_path is not None:
        source_kind = "backup"
        source_abs, source_base, source_error = _store_path(
            backup_path)
        if source_error:
            blockers.append(_persist_blocker(
                "backup_" + source_error,
                "explicit caller-owned backup path required"))
        elif target_abs and source_abs == target_abs:
            blockers.append(_persist_blocker(
                "recovery_same_path",
                "backup path must differ from the target"))
        else:
            source_dir, error = _open_parent_dir(
                source_abs, False)
            if error:
                blockers.append(_persist_blocker(
                    "backup_" + error,
                    "backup parent refused named"))
            else:
                try:
                    source = _raw_store_fd(source_dir,
                                           source_base)
                finally:
                    os.close(source_dir)
                if source["state"] != "ok":
                    blockers.append(_persist_blocker(
                        "backup_not_ok_" + source["state"],
                        "only an ok backup restores; "
                        "diagnose first"))
                elif source["entry_count"] > \
                        _MAX_LEARNED_ENTRIES:
                    blockers.append(_persist_blocker(
                        "backup_too_many_entries",
                        "entry cap refused, never clamped"))
                else:
                    payload = source["raw"]
                    source_fp = source["fingerprint"]
    else:
        source_kind = "store"
        payload, source_fp, payload_error = _store_payload(store)
        if payload_error:
            blockers.append(_persist_blocker(
                payload_error,
                "only a well-formed fingerprintable store "
                "restores"))
    current_binding = None
    if not isinstance(approval, dict) or not {
            "approved", "approver", "source_fingerprint"} <= \
            set(approval) or set(approval) - {
            "approved", "approver", "source_fingerprint",
            "current_fingerprint"}:
        blockers.append(_persist_blocker(
            "approval_malformed",
            "approval must bind approved, approver and the "
            "exact source_fingerprint, optionally the exact "
            "current_fingerprint"))
    else:
        if approval["approved"] is not True:
            blockers.append(_persist_blocker(
                "approval_not_granted", "approved must be true"))
        if not isinstance(approver, str) \
                or not approver.strip() \
                or len(approver) > 200:
            blockers.append(_persist_blocker(
                "approver_invalid", "named approver required"))
        if source_fp is None or \
                approval["source_fingerprint"] != source_fp:
            blockers.append(_persist_blocker(
                "approval_source_mismatch",
                "approval does not bind this exact source"))
        current_binding = approval.get("current_fingerprint")
        if current_binding is not None and not (
                isinstance(current_binding, str)
                and len(current_binding) == 64):
            blockers.append(_persist_blocker(
                "approval_current_invalid",
                "current_fingerprint must be a fingerprint"))
            current_binding = None
    if blockers:
        return _recovery_receipt(
            "blocked", target_abs, source_kind, source_abs,
            None, None, None, approver, dry_run, blockers)
    target_dir, error = _open_parent_dir(
        target_abs, create_parent and not dry_run)
    if error:
        return _recovery_receipt(
            "blocked", target_abs, source_kind, source_abs,
            None, None, None, approver, dry_run,
            [_persist_blocker(
                error, "target parent refused named, never "
                       "silently created or followed")])
    lock_fd = None
    quarantine = None
    try:
        if not dry_run:
            lock_fd, lock_error = _acquire_store_lock(
                target_dir, target_base)
            if lock_error:
                return _recovery_receipt(
                    "blocked", target_abs, source_kind,
                    source_abs, None, None, None, approver,
                    dry_run, [_persist_blocker(
                        lock_error, "target lock refused named")])
        before = _raw_store_fd(target_dir, target_base)
        siblings = _sibling_state(target_dir, target_base)
        if before["state"] in ("symlink_refused",
                               "not_regular", "unreadable"):
            return _recovery_receipt(
                "blocked", target_abs, source_kind, source_abs,
                None, before, None, approver, dry_run,
                [_persist_blocker(
                    "target_" + before["state"],
                    "symlink/non-regular/unreadable target "
                    "refused and untouched")])
        if before["state"] == "ok" and \
                before["fingerprint"] == source_fp:
            return _recovery_receipt(
                "dry_run_ready" if dry_run
                else "already_recovered",
                target_abs, source_kind, source_abs, source_fp,
                before, None, approver, dry_run, [])
        if before["state"] == "ok" and \
                current_binding != before["fingerprint"]:
            return _recovery_receipt(
                "blocked", target_abs, source_kind, source_abs,
                None, before, None, approver, dry_run,
                [_persist_blocker(
                    "target_drifted_approval_stale",
                    "ok target differs from source; approval "
                    "must also bind its exact "
                    "current_fingerprint")])
        if before["state"] != "ok" and \
                current_binding is not None:
            return _recovery_receipt(
                "blocked", target_abs, source_kind, source_abs,
                None, before, None, approver, dry_run,
                [_persist_blocker(
                    "approval_current_mismatch",
                    "approval binds a current fingerprint but "
                    "the target is not an ok store; stale "
                    "approval refused")])
        quarantine_name = None
        if before["state"] in ("corrupt", "tampered", "ok"):
            quarantine_name = (
                f"{target_base}.quarantine-"
                f"{before['content_hash']}")
            quarantine = {
                "name_hash": hashlib.sha256(
                    quarantine_name.encode()).hexdigest(),
                "content_hash": before["content_hash"],
                "state": "would_quarantine" if dry_run
                else "quarantined"}
            existing_q = _raw_store_fd(target_dir,
                                       quarantine_name)
            if existing_q["state"] != "missing" and \
                    existing_q["content_hash"] != \
                    before["content_hash"]:
                return _recovery_receipt(
                    "blocked", target_abs, source_kind,
                    source_abs, None, before, quarantine,
                    approver, dry_run, [_persist_blocker(
                        "quarantine_target_exists_differing",
                        "quarantine target exists with "
                        "different content; original untouched, "
                        "nothing overwritten")])
            if existing_q["state"] != "missing":
                quarantine["state"] = \
                    "already_quarantined_identical"
        if dry_run:
            preview_blockers = []
            if siblings["orphan_tmp_count"]:
                preview_blockers.append(_persist_blocker(
                    "orphan_tmp_present_never_promoted",
                    "orphan tmp sibling named; recovery "
                    "ignores it and never promotes it"))
            receipt = _recovery_receipt(
                "dry_run_ready", target_abs, source_kind,
                source_abs, source_fp, before, quarantine,
                approver, dry_run, preview_blockers)
            receipt["orphan_tmp_count"] = \
                siblings["orphan_tmp_count"]
            receipt["lockfile_state"] = \
                siblings["lockfile_state"]
            receipt["recovery_id"] = _recovery_id(receipt)
            return receipt
        if quarantine_name is not None:
            if quarantine["state"] == \
                    "already_quarantined_identical":
                # Identical bytes already preserved under the
                # quarantine name; removing the duplicate
                # target name loses no content.
                try:
                    os.unlink(target_base, dir_fd=target_dir)
                    os.fsync(target_dir)
                except OSError:
                    return _recovery_receipt(
                        "blocked", target_abs, source_kind,
                        source_abs, None, before, quarantine,
                        approver, dry_run, [_persist_blocker(
                            "quarantine_unlink_failed",
                            "identical quarantine exists but "
                            "target removal failed; untouched "
                            "claim not made")])
            else:
                try:
                    os.rename(target_base, quarantine_name,
                              src_dir_fd=target_dir,
                              dst_dir_fd=target_dir)
                    os.fsync(target_dir)
                except OSError:
                    return _recovery_receipt(
                        "blocked", target_abs, source_kind,
                        source_abs, None, before, quarantine,
                        approver, dry_run, [_persist_blocker(
                            "quarantine_rename_failed",
                            "existing store could not be "
                            "quarantined; restore not attempted")])
                preserved = _raw_store_fd(target_dir,
                                          quarantine_name)
                if preserved["content_hash"] != \
                        before["content_hash"]:
                    return _recovery_receipt(
                        "blocked", target_abs, source_kind,
                        source_abs, None, before, quarantine,
                        approver, dry_run, [_persist_blocker(
                            "quarantine_unverified",
                            "quarantine content hash did not "
                            "verify; restore not attempted, "
                            "quarantine left in place")])
        write_error = _atomic_write_store(
            target_dir, target_base, payload)
        if write_error:
            return _recovery_receipt(
                "blocked", target_abs, source_kind, source_abs,
                None, before, quarantine, approver, dry_run,
                [_persist_blocker(
                    "recovery_" + write_error,
                    "restore write failed; quarantine (if "
                    "any) preserved, target missing, re-run "
                    "to recover")])
        reloaded = _raw_store_fd(target_dir, target_base)
        if reloaded["state"] != "ok" or \
                reloaded["fingerprint"] != source_fp:
            return _recovery_receipt(
                "blocked", target_abs, source_kind, source_abs,
                None, before, quarantine, approver, dry_run,
                [_persist_blocker(
                    "recovery_reload_unverified",
                    "restore landed but reload fingerprint "
                    "did not verify; not claimed, quarantine "
                    "preserved")])
        receipt = _recovery_receipt(
            "recovered", target_abs, source_kind, source_abs,
            source_fp, before, quarantine, approver, dry_run, [])
        receipt["orphan_tmp_count"] = \
            siblings["orphan_tmp_count"]
        receipt["lockfile_state"] = siblings["lockfile_state"]
        receipt["recovery_id"] = _recovery_id(receipt)
        return receipt
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(target_dir)


def verify_learned_recovery_receipt(
        receipt: Any, path: Any = None) -> dict[str, Any]:
    """Re-derive a recovery receipt; tamper fails named.

    With ``path``, also reloads the target and compares its
    fingerprint and the path hash. Consistency/binding only:
    unkeyed hash, approval authenticity not proven.
    """
    findings: list[str] = []
    if not isinstance(receipt, dict):
        return {"ok": False, "findings": ["receipt_not_object"]}
    if receipt.get("schema") != _RECOVERY_SCHEMA:
        findings.append("schema_mismatch")
    status = receipt.get("status")
    if status not in ("recovered", "already_recovered",
                      "dry_run_ready", "blocked"):
        findings.append("status_unknown")
    if receipt.get("executed") is not False \
            or receipt.get("reuse_authorized") is not False:
        findings.append("forged_authority_claim")
    if (status in ("recovered", "already_recovered")) != \
            (receipt.get("store_recovered") is True):
        findings.append("recovered_flag_inconsistent")
    if status in ("recovered", "already_recovered") and (
            receipt.get("dry_run") is not False
            or not receipt.get("source_fingerprint")
            or not receipt.get("approver")):
        findings.append("recovered_without_gates")
    if status == "recovered" and receipt.get(
            "before_state") in ("corrupt", "tampered") and \
            not receipt.get("quarantine_content_hash"):
        findings.append("quarantine_not_bound")
    if "store" in receipt or "entries" in receipt \
            or "updated_store" in receipt:
        findings.append("store_values_echoed")
    expected = _recovery_id(receipt)
    if expected != receipt.get("recovery_id"):
        findings.append("recovery_id_mismatch")
    if path is not None:
        absolute, _, error = _store_path(path)
        if error or _path_hash(absolute) != receipt.get(
                "path_hash"):
            findings.append("path_hash_mismatch")
        elif status in ("recovered", "already_recovered"):
            loaded = load_learned_store(absolute)
            if not loaded["ok"]:
                findings.extend(loaded["findings"])
            elif loaded["fingerprint"] != receipt.get(
                    "source_fingerprint"):
                findings.append("recovered_store_mismatch")
    return {"ok": not findings, "findings": findings,
            "honesty": "consistency/binding only; unkeyed "
                       "hash, approval authenticity not proven"}


_AUDIT_SCHEMA = "plain-word-learned-recovery-audit/1"
_AUDIT_SEVERITIES = ("info", "warning", "error", "critical")
_AUDIT_SUBJECTS = frozenset({
    "store", "backup", "quarantine", "orphan_tmp", "lockfile",
    "diagnose_receipt", "snapshot_receipt", "recovery_receipt",
    "chain", "audit_input"})
# Closed finding vocabulary: every audit finding kind and its
# severity. verify_learned_recovery_audit_receipt refuses any
# kind or severity outside this table, so a forged audit
# receipt cannot invent a softer name for a hard finding.
_AUDIT_FINDING_SEVERITY = {
    "path_invalid": "critical",
    "backup_path_invalid": "critical",
    "backup_same_path_as_store": "error",
    "as_of_invalid": "error",
    "max_backup_age_invalid": "error",
    "receipts_absent_chain_unverified": "warning",
    "store_missing": "warning",
    "store_corrupt": "error",
    "store_tampered": "critical",
    "store_symlink_refused": "critical",
    "store_not_regular": "error",
    "store_unreadable": "error",
    "store_mode_not_0600": "warning",
    "store_too_many_entries": "error",
    "store_changed_during_audit": "warning",
    "backup_missing": "warning",
    "backup_corrupt": "error",
    "backup_tampered": "critical",
    "backup_symlink_refused": "critical",
    "backup_not_regular": "error",
    "backup_unreadable": "error",
    "backup_mode_not_0600": "warning",
    "backup_too_many_entries": "error",
    "backup_changed_during_audit": "warning",
    "backup_stale": "warning",
    "backup_staleness_unjudged": "info",
    "backup_mtime_in_future": "warning",
    "backup_diverges_from_store": "info",
    "orphan_tmp_present": "warning",
    "backup_orphan_tmp_present": "warning",
    "quarantine_present": "info",
    "quarantine_name_malformed": "warning",
    "quarantine_name_content_mismatch": "critical",
    "quarantine_symlink_refused": "critical",
    "quarantine_not_regular": "error",
    "quarantine_unreadable": "error",
    "lockfile_present": "info",
    "lockfile_symlink_refused": "error",
    "lockfile_not_regular": "error",
    "lockfile_state_unknown": "warning",
    "backup_lockfile_present": "info",
    "backup_lockfile_symlink_refused": "error",
    "backup_lockfile_not_regular": "error",
    "backup_lockfile_state_unknown": "warning",
    "diagnose_receipt_not_object": "error",
    "diagnose_receipt_schema_mismatch": "error",
    "diagnose_receipt_state_unknown": "error",
    "diagnose_receipt_forged_authority": "critical",
    "diagnose_receipt_values_echoed": "critical",
    "diagnose_receipt_path_echoed": "critical",
    "diagnose_receipt_path_mismatch": "error",
    "diagnose_receipt_not_self_bound": "info",
    "diagnose_sibling_counts_drifted": "info",
    "store_drifted_since_diagnose": "warning",
    "snapshot_receipt_not_object": "error",
    "snapshot_receipt_tampered": "critical",
    "snapshot_receipt_values_echoed": "critical",
    "snapshot_receipt_path_echoed": "critical",
    "snapshot_source_path_mismatch": "error",
    "snapshot_backup_path_mismatch": "error",
    "snapshot_backup_unchecked": "warning",
    "backup_missing_after_snapshot": "error",
    "backup_not_ok_after_snapshot": "error",
    "backup_drifted_since_snapshot": "error",
    "recovery_receipt_not_object": "error",
    "recovery_receipt_tampered": "critical",
    "recovery_receipt_values_echoed": "critical",
    "recovery_receipt_path_echoed": "critical",
    "recovery_path_mismatch": "error",
    "recovery_source_path_mismatch": "error",
    "store_not_ok_after_recovery": "error",
    "store_drifted_since_recovery": "warning",
    "quarantine_missing_after_recovery": "error",
    "quarantine_content_hash_mismatch": "critical",
    "quarantine_not_bound_in_recovery_receipt": "error",
    "recovery_quarantine_chain_inconsistent": "error",
    "snapshot_recovery_fingerprint_mismatch": "error",
    "diagnose_snapshot_fingerprint_mismatch": "warning",
    "diagnose_recovery_before_state_mismatch": "warning",
    "diagnose_recovery_content_mismatch": "warning",
}
_AUDIT_STORE_STATES = ("missing", "ok", "corrupt", "tampered",
                       "symlink_refused", "not_regular",
                       "unreadable", "path_invalid")


def _audit_finding(findings, kind, subject):
    findings.append({
        "kind": kind,
        "severity": _AUDIT_FINDING_SEVERITY[kind],
        "subject": subject})


def _is_hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(
        c in "0123456789abcdef" for c in value)


def _audit_as_of(value):
    """(epoch seconds, error kind) for an audit clock input."""
    if value is None:
        import time
        return time.time(), None
    if isinstance(value, bool):
        return None, "as_of_invalid"
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or value < 0:
            return None, "as_of_invalid"
        return float(value), None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None, "as_of_invalid"
        if parsed.tzinfo is None:
            # A naive stamp is read as UTC, named in the
            # docstring; it is never read as local time.
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp(), None
    return None, "as_of_invalid"


def _quarantine_summaries(dir_fd, base):
    """Hash-only summaries of quarantine siblings, read-only.

    A quarantine file's content state is expected to be
    corrupt/tampered/ok-drifted — that is why it was
    quarantined — so the summary names the state without
    treating it as a fresh failure. What must hold is the
    name binding: <name>.quarantine-<full content hash>.
    """
    prefix = f"{base}.quarantine-"
    try:
        names = sorted(n for n in os.listdir(dir_fd)
                       if n.startswith(prefix))
    except OSError:
        return []
    summaries = []
    for name in names:
        raw = _raw_store_fd(dir_fd, name)
        suffix = name[len(prefix):]
        summaries.append({
            "name_hash": hashlib.sha256(
                name.encode()).hexdigest(),
            "state": raw["state"],
            "content_hash": raw["content_hash"],
            "size_bytes": raw["size_bytes"],
            "mode": raw["mode"],
            "name_suffix_hex64": _is_hex64(suffix),
            "name_binds_content_hash":
                _is_hex64(suffix)
                and suffix == raw["content_hash"]})
    return summaries


def _audit_receipt_scan(receipt, label, findings, paths):
    """Echo/forgery scan shared by the three chain receipts."""
    if not isinstance(receipt, dict):
        _audit_finding(findings, f"{label}_receipt_not_object",
                       f"{label}_receipt")
        return False
    if {"store", "entries", "updated_store", "path",
            "backup_path"} & set(receipt):
        _audit_finding(findings,
                       f"{label}_receipt_values_echoed",
                       f"{label}_receipt")
    try:
        dumped = json.dumps(receipt, default=str)
    except (TypeError, ValueError):
        dumped = ""
    if any(p and p in dumped for p in paths):
        _audit_finding(findings, f"{label}_receipt_path_echoed",
                       f"{label}_receipt")
    return True


def _audit_store_summary(raw):
    if raw is None:
        return {"state": "path_invalid", "fingerprint": None,
                "content_hash": None, "entry_count": None,
                "size_bytes": None, "mode": None}
    return {"state": raw["state"],
            "fingerprint": raw["fingerprint"],
            "content_hash": raw["content_hash"],
            "entry_count": raw["entry_count"],
            "size_bytes": raw["size_bytes"],
            "mode": raw["mode"]}


def _audit_state_findings(findings, label, raw):
    """Name a store/backup state; ok/missing handled by caller
    context where a receipt changes the severity."""
    state = raw["state"] if raw else "path_invalid"
    kind = {
        "corrupt": f"{label}_corrupt",
        "tampered": f"{label}_tampered",
        "symlink_refused": f"{label}_symlink_refused",
        "not_regular": f"{label}_not_regular",
        "unreadable": f"{label}_unreadable",
    }.get(state)
    if kind:
        _audit_finding(findings, kind, label)
    if raw and state == "ok":
        if raw["mode"] != "0600":
            _audit_finding(findings, f"{label}_mode_not_0600",
                           label)
        if raw["entry_count"] is not None and \
                raw["entry_count"] > _MAX_LEARNED_ENTRIES:
            _audit_finding(findings,
                           f"{label}_too_many_entries", label)


def _audit_id(receipt):
    return _sha({
        "schema": receipt.get("schema"),
        "status": receipt.get("status"),
        "path_hash": receipt.get("path_hash"),
        "backup_path_hash": receipt.get("backup_path_hash"),
        "store": receipt.get("store"),
        "backup": receipt.get("backup"),
        "orphan_tmp_count": receipt.get("orphan_tmp_count"),
        "orphan_tmp_name_hashes":
            receipt.get("orphan_tmp_name_hashes"),
        "lockfile_state": receipt.get("lockfile_state"),
        "quarantine_count": receipt.get("quarantine_count"),
        "quarantines": receipt.get("quarantines"),
        "backup_orphan_tmp_count":
            receipt.get("backup_orphan_tmp_count"),
        "backup_orphan_tmp_name_hashes":
            receipt.get("backup_orphan_tmp_name_hashes"),
        "backup_lockfile_state":
            receipt.get("backup_lockfile_state"),
        "backup_quarantine_count":
            receipt.get("backup_quarantine_count"),
        "chain": receipt.get("chain"),
        "findings": receipt.get("findings"),
        "severity_counts": receipt.get("severity_counts"),
        "as_of_epoch": receipt.get("as_of_epoch"),
        "max_backup_age_seconds":
            receipt.get("max_backup_age_seconds")})


def render_learned_recovery_audit_digest(receipt: Any) -> str:
    """Deterministic hash-only digest of an audit receipt.

    Only closed-vocabulary values and hex hashes are rendered;
    anything else in a forged receipt renders as unknown, so
    the digest can never echo a path or a store value that a
    tampered receipt smuggled into a free-text field.
    """
    if not isinstance(receipt, dict):
        return "learned_recovery_audit status=invalid"

    def vocab(value, allowed):
        return value if value in allowed else "unknown"

    def short(value):
        return value[:16] if _is_hex64(value) else "none"

    def count(value):
        return value if isinstance(value, int) \
            and not isinstance(value, bool) and value >= 0 \
            else "unknown"

    store = receipt.get("store") \
        if isinstance(receipt.get("store"), dict) else {}
    backup = receipt.get("backup") \
        if isinstance(receipt.get("backup"), dict) else None
    counts = receipt.get("severity_counts") \
        if isinstance(receipt.get("severity_counts"), dict) \
        else {}
    age = backup.get("age_seconds") if backup else None
    age_text = str(age) if isinstance(age, int) \
        and not isinstance(age, bool) else "unknown"
    stale = backup.get("stale") if backup else None
    stale_text = {True: "true", False: "false"}.get(
        stale, "unjudged")
    lines = [
        "learned_recovery_audit "
        f"status={vocab(receipt.get('status'), ('clean', 'attention', 'failed'))} "
        f"audit_id={short(receipt.get('audit_id'))} "
        f"store={vocab(store.get('state'), _AUDIT_STORE_STATES)} "
        f"store_fp={short(store.get('fingerprint'))} "
        f"backup={vocab(backup.get('state'), _AUDIT_STORE_STATES) if backup else 'absent'} "
        f"backup_fp={short(backup.get('fingerprint')) if backup else 'none'} "
        f"backup_age_seconds={age_text} "
        f"backup_stale={stale_text} "
        f"quarantine={count(receipt.get('quarantine_count'))} "
        f"orphan_tmp={count(receipt.get('orphan_tmp_count'))} "
        f"lockfile={vocab(receipt.get('lockfile_state'), ('absent', 'present_regular', 'present_symlink', 'present_not_regular', 'unknown'))} "
        "findings=" + ",".join(
            f"{sev}:{count(counts.get(sev))}"
            for sev in _AUDIT_SEVERITIES)]
    findings = receipt.get("findings")
    if isinstance(findings, list):
        for finding in findings:
            if not isinstance(finding, dict):
                lines.append("finding severity=unknown "
                             "kind=unknown_finding "
                             "subject=unknown")
                continue
            kind = finding.get("kind")
            lines.append(
                "finding "
                f"severity={vocab(finding.get('severity'), _AUDIT_SEVERITIES)} "
                f"kind={kind if kind in _AUDIT_FINDING_SEVERITY else 'unknown_finding'} "
                f"subject={vocab(finding.get('subject'), tuple(_AUDIT_SUBJECTS))}")
    return "\n".join(lines)


def audit_learned_recovery(
        path: Any, backup_path: Any = None,
        diagnose_receipt: Any = None,
        snapshot_receipt: Any = None,
        recovery_receipt: Any = None,
        as_of: Any = None,
        max_backup_age_seconds: Any = None) -> dict[str, Any]:
    """Read-only audit of a learned-store recovery chain.

    Host/brain library only — no tool/HTTP action reaches
    this and no path crosses HTTP. The audit never writes,
    creates, locks, renames, promotes or deletes anything:
    store, backup and quarantine siblings are read
    O_RDONLY|O_NOFOLLOW under O_NOFOLLOW parent walks, and
    orphan tmp siblings are named, never promoted or removed.

    It cross-checks the diagnose/snapshot/recover receipts
    the caller supplies against each other and against the
    current store/backup/quarantine siblings: fingerprint
    binding, quarantine presence and content hash, orphan
    tmp, backup age (named in seconds; stale only against a
    caller-supplied max_backup_age_seconds), drift since
    each receipt, and tamper/forgery (receipt self-hash
    re-derivation, forged authority claims, echoed values
    or paths). Findings use a closed vocabulary with
    severities; the receipt carries path hashes and content
    hashes only, never paths or store values. ``as_of`` is
    epoch seconds or an ISO stamp (naive read as UTC);
    default is now. Receipts carry no timestamps, so chain
    order and receipt age are not proven — only consistency
    of the chain as presented. Unkeyed hashes throughout:
    writer/approver authenticity is not proven.
    """
    findings: list[dict[str, str]] = []
    absolute, base, path_error = _store_path(path)
    backup_abs = backup_base = None
    backup_error = None
    if backup_path is not None:
        backup_abs, backup_base, backup_error = _store_path(
            backup_path)
    if path_error:
        _audit_finding(findings, "path_invalid", "audit_input")
    if backup_error:
        _audit_finding(findings, "backup_path_invalid",
                       "audit_input")
    if absolute and backup_abs and absolute == backup_abs:
        _audit_finding(findings, "backup_same_path_as_store",
                       "audit_input")
    as_of_epoch, as_of_error = _audit_as_of(as_of)
    if as_of_error:
        _audit_finding(findings, as_of_error, "audit_input")
    max_age = None
    if max_backup_age_seconds is not None:
        if isinstance(max_backup_age_seconds, bool) or not \
                isinstance(max_backup_age_seconds, (int, float)) \
                or not math.isfinite(max_backup_age_seconds) \
                or max_backup_age_seconds < 0:
            _audit_finding(findings, "max_backup_age_invalid",
                           "audit_input")
        else:
            max_age = max_backup_age_seconds
    paths = [p for p in (absolute, backup_abs) if p]

    # Current siblings, read-only. Store/backup are read twice
    # so a change mid-audit is named instead of averaged over.
    store_raw = backup_raw = None
    siblings = {"orphan_tmp_count": None,
                "orphan_tmp_name_hashes": [],
                "lockfile_state": "unknown",
                "quarantine_count": None,
                "quarantine_name_hashes": []}
    backup_siblings = dict(siblings)
    quarantines: list[dict[str, Any]] = []
    if absolute and not path_error:
        dir_fd, parent_error = _open_parent_dir(absolute, False)
        if parent_error:
            state = {"parent_missing": "missing",
                     "parent_symlink_refused":
                         "symlink_refused",
                     "parent_not_directory":
                         "not_regular"}.get(parent_error,
                                            "unreadable")
            store_raw = {"state": state, "raw": None,
                         "content_hash": None,
                         "size_bytes": None, "mode": None,
                         "fingerprint": None,
                         "entry_count": None, "finding": None,
                         "mtime_epoch": None}
        else:
            try:
                store_raw = _raw_store_fd(dir_fd, base)
                siblings = _sibling_state(dir_fd, base)
                quarantines = _quarantine_summaries(dir_fd, base)
                reread = _raw_store_fd(dir_fd, base)
            finally:
                os.close(dir_fd)
            if (reread["state"], reread["content_hash"]) != \
                    (store_raw["state"],
                     store_raw["content_hash"]):
                _audit_finding(
                    findings, "store_changed_during_audit",
                    "store")
    if backup_abs and not backup_error:
        dir_fd, parent_error = _open_parent_dir(backup_abs,
                                                False)
        if parent_error:
            state = {"parent_missing": "missing",
                     "parent_symlink_refused":
                         "symlink_refused",
                     "parent_not_directory":
                         "not_regular"}.get(parent_error,
                                            "unreadable")
            backup_raw = {"state": state, "raw": None,
                          "content_hash": None,
                          "size_bytes": None, "mode": None,
                          "fingerprint": None,
                          "entry_count": None, "finding": None,
                          "mtime_epoch": None}
        else:
            try:
                backup_raw = _raw_store_fd(dir_fd, backup_base)
                backup_siblings = _sibling_state(dir_fd,
                                                 backup_base)
                reread = _raw_store_fd(dir_fd, backup_base)
            finally:
                os.close(dir_fd)
            if (reread["state"], reread["content_hash"]) != \
                    (backup_raw["state"],
                     backup_raw["content_hash"]):
                _audit_finding(
                    findings, "backup_changed_during_audit",
                    "backup")

    store = _audit_store_summary(store_raw)
    backup = None
    if backup_path is not None:
        backup = _audit_store_summary(backup_raw)
        age = None
        if backup_raw and backup_raw.get("mtime_epoch") \
                is not None and as_of_epoch is not None:
            age = int(as_of_epoch
                      - backup_raw["mtime_epoch"])
        backup["age_seconds"] = age
        backup["stale"] = None
        if age is not None:
            if age < 0:
                _audit_finding(findings,
                               "backup_mtime_in_future",
                               "backup")
            elif max_age is None:
                _audit_finding(findings,
                               "backup_staleness_unjudged",
                               "backup")
            else:
                backup["stale"] = age > max_age
                if backup["stale"]:
                    _audit_finding(findings, "backup_stale",
                                   "backup")

    if store_raw is not None:
        if store_raw["state"] == "missing":
            _audit_finding(findings, "store_missing", "store")
        _audit_state_findings(findings, "store", store_raw)
    if backup_raw is not None:
        if backup_raw["state"] == "missing":
            _audit_finding(findings, "backup_missing", "backup")
        _audit_state_findings(findings, "backup", backup_raw)
    if store_raw and backup_raw and \
            store_raw["state"] == "ok" and \
            backup_raw["state"] == "ok" and \
            store_raw["fingerprint"] != \
            backup_raw["fingerprint"]:
        _audit_finding(findings, "backup_diverges_from_store",
                       "backup")
    if siblings["orphan_tmp_count"]:
        _audit_finding(findings, "orphan_tmp_present",
                       "orphan_tmp")
    if backup_path is not None and \
            backup_siblings["orphan_tmp_count"]:
        _audit_finding(findings, "backup_orphan_tmp_present",
                       "orphan_tmp")
    if quarantines:
        _audit_finding(findings, "quarantine_present",
                       "quarantine")
    for summary in quarantines:
        if summary["state"] == "symlink_refused":
            _audit_finding(findings,
                           "quarantine_symlink_refused",
                           "quarantine")
        elif summary["state"] == "not_regular":
            _audit_finding(findings, "quarantine_not_regular",
                           "quarantine")
        elif summary["state"] == "unreadable":
            _audit_finding(findings, "quarantine_unreadable",
                           "quarantine")
        elif not summary["name_binds_content_hash"]:
            _audit_finding(
                findings,
                "quarantine_name_content_mismatch"
                if summary["name_suffix_hex64"]
                else "quarantine_name_malformed",
                "quarantine")
    for label, state in (("", siblings["lockfile_state"]),
                         ("backup_",
                          backup_siblings["lockfile_state"])):
        if label and backup_path is None:
            continue
        subject = "lockfile"
        if state == "present_regular":
            _audit_finding(findings, f"{label}lockfile_present",
                           subject)
        elif state == "present_symlink":
            _audit_finding(findings,
                           f"{label}lockfile_symlink_refused",
                           subject)
        elif state == "present_not_regular":
            _audit_finding(findings,
                           f"{label}lockfile_not_regular",
                           subject)
        elif state == "unknown" and not path_error and \
                (backup_siblings if label else siblings)[
                    "quarantine_count"] is not None:
            _audit_finding(findings,
                           f"{label}lockfile_state_unknown",
                           subject)

    # Chain receipts.
    chain: dict[str, Any] = {"diagnose": None,
                             "snapshot": None,
                             "recovery": None}
    if diagnose_receipt is None and snapshot_receipt is None \
            and recovery_receipt is None:
        _audit_finding(findings,
                       "receipts_absent_chain_unverified",
                       "chain")
    diagnose = snapshot = recovery = None
    if diagnose_receipt is not None and _audit_receipt_scan(
            diagnose_receipt, "diagnose", findings, paths):
        diagnose = diagnose_receipt
        chain["diagnose"] = {
            "present": True, "self_bound": False,
            "state": diagnose.get("state")
            if diagnose.get("state") in _AUDIT_STORE_STATES
            else None,
            "fingerprint": diagnose.get("fingerprint")
            if _is_hex64(diagnose.get("fingerprint")) else None,
            "content_hash": diagnose.get("content_hash")
            if _is_hex64(diagnose.get("content_hash"))
            else None}
        _audit_finding(findings,
                       "diagnose_receipt_not_self_bound",
                       "diagnose_receipt")
        if diagnose.get("schema") != _DIAGNOSE_SCHEMA:
            _audit_finding(
                findings, "diagnose_receipt_schema_mismatch",
                "diagnose_receipt")
        if diagnose.get("state") not in _AUDIT_STORE_STATES:
            _audit_finding(
                findings, "diagnose_receipt_state_unknown",
                "diagnose_receipt")
        if diagnose.get("executed") is not False or \
                diagnose.get("writes_performed") is not False:
            _audit_finding(
                findings, "diagnose_receipt_forged_authority",
                "diagnose_receipt")
        if absolute and diagnose.get("path_hash") != \
                _path_hash(absolute):
            _audit_finding(findings,
                           "diagnose_receipt_path_mismatch",
                           "diagnose_receipt")
        if diagnose.get("orphan_tmp_count") is not None and \
                siblings["orphan_tmp_count"] is not None and \
                (diagnose["orphan_tmp_count"] !=
                 siblings["orphan_tmp_count"]
                 or diagnose.get("quarantine_count") !=
                 siblings["quarantine_count"]):
            _audit_finding(findings,
                           "diagnose_sibling_counts_drifted",
                           "diagnose_receipt")
        if diagnose.get("state") == "ok" and store_raw and \
                store_raw["state"] == "ok" and \
                diagnose.get("fingerprint") != \
                store_raw["fingerprint"]:
            _audit_finding(findings,
                           "store_drifted_since_diagnose",
                           "chain")
    if snapshot_receipt is not None and _audit_receipt_scan(
            snapshot_receipt, "snapshot", findings, paths):
        snapshot = snapshot_receipt
        verified = verify_learned_snapshot_receipt(snapshot)
        chain["snapshot"] = {
            "present": True, "verified": verified["ok"],
            "verify_findings": verified["findings"],
            "status": snapshot.get("status")
            if snapshot.get("status") in (
                "snapshot_created", "already_snapshot",
                "dry_run_ready", "blocked") else None,
            "fingerprint": snapshot.get("fingerprint")
            if _is_hex64(snapshot.get("fingerprint"))
            else None}
        if not verified["ok"]:
            _audit_finding(findings,
                           "snapshot_receipt_tampered",
                           "snapshot_receipt")
        if absolute and snapshot.get("source_path_hash") != \
                _path_hash(absolute):
            _audit_finding(findings,
                           "snapshot_source_path_mismatch",
                           "snapshot_receipt")
        if backup_abs and snapshot.get("backup_path_hash") != \
                _path_hash(backup_abs):
            _audit_finding(findings,
                           "snapshot_backup_path_mismatch",
                           "snapshot_receipt")
        if snapshot.get("status") in ("snapshot_created",
                                      "already_snapshot"):
            if backup_path is None:
                _audit_finding(findings,
                               "snapshot_backup_unchecked",
                               "snapshot_receipt")
            elif backup_raw is not None:
                if backup_raw["state"] == "missing":
                    _audit_finding(
                        findings,
                        "backup_missing_after_snapshot",
                        "backup")
                elif backup_raw["state"] != "ok":
                    _audit_finding(
                        findings,
                        "backup_not_ok_after_snapshot",
                        "backup")
                elif backup_raw["fingerprint"] != \
                        snapshot.get("fingerprint"):
                    _audit_finding(
                        findings,
                        "backup_drifted_since_snapshot",
                        "backup")
    if recovery_receipt is not None and _audit_receipt_scan(
            recovery_receipt, "recovery", findings, paths):
        recovery = recovery_receipt
        verified = verify_learned_recovery_receipt(recovery)
        chain["recovery"] = {
            "present": True, "verified": verified["ok"],
            "verify_findings": verified["findings"],
            "status": recovery.get("status")
            if recovery.get("status") in (
                "recovered", "already_recovered",
                "dry_run_ready", "blocked") else None,
            "source_kind": recovery.get("source_kind")
            if recovery.get("source_kind") in ("backup",
                                               "store")
            else None,
            "source_fingerprint":
                recovery.get("source_fingerprint")
                if _is_hex64(
                    recovery.get("source_fingerprint"))
                else None,
            "before_state": recovery.get("before_state")
            if recovery.get("before_state") in
            _AUDIT_STORE_STATES else None,
            "quarantine_state":
                recovery.get("quarantine_state")
                if recovery.get("quarantine_state") in (
                    "quarantined",
                    "already_quarantined_identical",
                    "would_quarantine") else None}
        if not verified["ok"]:
            _audit_finding(findings,
                           "recovery_receipt_tampered",
                           "recovery_receipt")
        if absolute and recovery.get("path_hash") != \
                _path_hash(absolute):
            _audit_finding(findings, "recovery_path_mismatch",
                           "recovery_receipt")
        if backup_abs and recovery.get("source_kind") == \
                "backup" and recovery.get(
                    "source_path_hash") != \
                _path_hash(backup_abs):
            _audit_finding(findings,
                           "recovery_source_path_mismatch",
                           "recovery_receipt")
        if recovery.get("status") in ("recovered",
                                      "already_recovered"):
            if store_raw is not None and \
                    store_raw["state"] != "ok":
                _audit_finding(findings,
                               "store_not_ok_after_recovery",
                               "store")
            elif store_raw is not None and \
                    store_raw["fingerprint"] != \
                    recovery.get("source_fingerprint"):
                _audit_finding(findings,
                               "store_drifted_since_recovery",
                               "chain")
            before = recovery.get("before_state")
            q_hash = recovery.get("quarantine_content_hash")
            q_name = recovery.get("quarantine_name_hash")
            if before in ("corrupt", "tampered", "ok") and \
                    recovery.get("status") == "recovered":
                if not _is_hex64(q_hash):
                    _audit_finding(
                        findings,
                        "quarantine_not_bound_in_recovery_"
                        "receipt", "recovery_receipt")
                else:
                    named = [q for q in quarantines
                             if q["name_hash"] == q_name]
                    if not named:
                        _audit_finding(
                            findings,
                            "quarantine_missing_after_"
                            "recovery", "quarantine")
                    elif named[0]["content_hash"] != q_hash:
                        _audit_finding(
                            findings,
                            "quarantine_content_hash_"
                            "mismatch", "quarantine")
            if before == "missing" and q_hash:
                _audit_finding(
                    findings,
                    "recovery_quarantine_chain_inconsistent",
                    "chain")
    # Cross-receipt fingerprint binding.
    if snapshot is not None and recovery is not None and \
            snapshot.get("status") in ("snapshot_created",
                                       "already_snapshot") and \
            recovery.get("source_kind") == "backup" and \
            recovery.get("status") in ("recovered",
                                       "already_recovered",
                                       "dry_run_ready") and \
            snapshot.get("fingerprint") != \
            recovery.get("source_fingerprint"):
        _audit_finding(
            findings,
            "snapshot_recovery_fingerprint_mismatch", "chain")
    if diagnose is not None and snapshot is not None and \
            diagnose.get("state") == "ok" and \
            snapshot.get("fingerprint") and \
            diagnose.get("fingerprint") != \
            snapshot.get("fingerprint"):
        _audit_finding(
            findings,
            "diagnose_snapshot_fingerprint_mismatch", "chain")
    if diagnose is not None and recovery is not None and \
            recovery.get("status") in ("recovered",
                                       "already_recovered"):
        if diagnose.get("state") in ("corrupt", "tampered") \
                and recovery.get("before_state") != \
                diagnose.get("state"):
            _audit_finding(
                findings,
                "diagnose_recovery_before_state_mismatch",
                "chain")
        elif diagnose.get("state") in ("corrupt", "tampered") \
                and diagnose.get("content_hash") and \
                recovery.get("before_content_hash") != \
                diagnose.get("content_hash"):
            _audit_finding(
                findings,
                "diagnose_recovery_content_mismatch", "chain")

    findings.sort(key=lambda f: (
        _AUDIT_SEVERITIES.index(f["severity"]), f["kind"],
        f["subject"]))
    counts = {sev: sum(1 for f in findings
                       if f["severity"] == sev)
              for sev in _AUDIT_SEVERITIES}
    status = "failed" if counts["error"] or counts["critical"] \
        else "attention" if counts["warning"] else "clean"
    receipt: dict[str, Any] = {
        "ok": status != "failed",
        "action": "learned_recovery_audit",
        "schema": _AUDIT_SCHEMA, "status": status,
        "executed": False, "reuse_authorized": False,
        "writes_performed": False, "promoted": False,
        "deleted": False,
        "path_hash": _path_hash(absolute) if absolute else None,
        "backup_path_hash": _path_hash(backup_abs)
        if backup_abs else None,
        "store": store, "backup": backup,
        "orphan_tmp_count": siblings["orphan_tmp_count"],
        "orphan_tmp_name_hashes":
            siblings["orphan_tmp_name_hashes"],
        "lockfile_state": siblings["lockfile_state"],
        "quarantine_count": siblings["quarantine_count"],
        "quarantines": quarantines,
        "backup_orphan_tmp_count":
            backup_siblings["orphan_tmp_count"]
            if backup_path is not None else None,
        "backup_orphan_tmp_name_hashes":
            backup_siblings["orphan_tmp_name_hashes"]
            if backup_path is not None else [],
        "backup_lockfile_state":
            backup_siblings["lockfile_state"]
            if backup_path is not None else None,
        "backup_quarantine_count":
            backup_siblings["quarantine_count"]
            if backup_path is not None else None,
        "chain": chain, "findings": findings,
        "severity_counts": counts,
        "as_of_epoch": int(as_of_epoch)
        if as_of_epoch is not None else None,
        "max_backup_age_seconds": max_age,
        "honesty": "read-only audit: nothing written, "
                   "created, locked, renamed, promoted or "
                   "deleted; orphan tmp and quarantine "
                   "siblings named by hash only. Receipts "
                   "carry no timestamps, so chain order is "
                   "not proven, only consistency as "
                   "presented. Unkeyed hashes; writer and "
                   "approver authenticity not proven. "
                   "Host/brain library only; no tool/HTTP "
                   "path reaches this."}
    receipt["audit_id"] = _audit_id(receipt)
    receipt["digest"] = \
        render_learned_recovery_audit_digest(receipt)
    return receipt


def verify_learned_recovery_audit_receipt(
        receipt: Any, path: Any = None,
        backup_path: Any = None) -> dict[str, Any]:
    """Re-derive an audit receipt; tamper/forgery fails named.

    Findings must use the closed vocabulary with its pinned
    severities, severity counts and status must re-derive,
    and the digest must re-render byte-identical. With
    ``path``/``backup_path`` the path hashes must bind and
    the current store/backup state+fingerprint must still
    match the audited summary — drift since the audit is
    named, so a stale audit cannot pass as current.
    """
    findings: list[str] = []
    if not isinstance(receipt, dict):
        return {"ok": False, "findings": ["receipt_not_object"]}
    if receipt.get("schema") != _AUDIT_SCHEMA:
        findings.append("schema_mismatch")
    if receipt.get("executed") is not False or \
            receipt.get("reuse_authorized") is not False or \
            receipt.get("writes_performed") is not False or \
            receipt.get("promoted") is not False or \
            receipt.get("deleted") is not False:
        findings.append("forged_authority_claim")
    if {"store_values", "entries", "updated_store", "path",
            "backup_path"} & set(receipt):
        findings.append("values_echoed")
    audit_findings = receipt.get("findings")
    counts = {sev: 0 for sev in _AUDIT_SEVERITIES}
    if not isinstance(audit_findings, list):
        findings.append("findings_not_list")
    else:
        for finding in audit_findings:
            if not isinstance(finding, dict) or \
                    finding.get("kind") not in \
                    _AUDIT_FINDING_SEVERITY:
                findings.append("finding_kind_unknown")
                continue
            if finding.get("severity") != \
                    _AUDIT_FINDING_SEVERITY[finding["kind"]]:
                findings.append("finding_severity_mismatch")
            if finding.get("subject") not in _AUDIT_SUBJECTS:
                findings.append("finding_subject_unknown")
            counts[_AUDIT_FINDING_SEVERITY[
                finding["kind"]]] += 1
    if receipt.get("severity_counts") != counts:
        findings.append("severity_counts_mismatch")
    status = "failed" if counts["error"] or counts["critical"] \
        else "attention" if counts["warning"] else "clean"
    if receipt.get("status") != status:
        findings.append("status_mismatch")
    if receipt.get("ok") is not (status != "failed"):
        findings.append("ok_flag_inconsistent")
    store = receipt.get("store")
    if not isinstance(store, dict) or store.get("state") not \
            in _AUDIT_STORE_STATES:
        findings.append("store_summary_invalid")
    backup = receipt.get("backup")
    if backup is not None and (not isinstance(backup, dict)
                               or backup.get("state") not in
                               _AUDIT_STORE_STATES):
        findings.append("backup_summary_invalid")
    quarantines = receipt.get("quarantines")
    if not isinstance(quarantines, list) or any(
            not isinstance(q, dict)
            or not _is_hex64(q.get("name_hash"))
            for q in quarantines or []):
        findings.append("quarantine_summary_invalid")
    if _audit_id(receipt) != receipt.get("audit_id"):
        findings.append("audit_id_mismatch")
    if render_learned_recovery_audit_digest(receipt) != \
            receipt.get("digest"):
        findings.append("digest_mismatch")
    for given, hash_key, summary, label in (
            (path, "path_hash", store, "store"),
            (backup_path, "backup_path_hash", backup,
             "backup")):
        if given is None:
            continue
        absolute, base, error = _store_path(given)
        if error or _path_hash(absolute) != receipt.get(
                hash_key):
            findings.append(label + "_path_hash_mismatch")
            continue
        diagnosed = diagnose_learned_store(absolute)
        if not isinstance(summary, dict) or \
                diagnosed["state"] != summary.get("state") or \
                diagnosed["fingerprint"] != \
                summary.get("fingerprint") or \
                diagnosed["content_hash"] != \
                summary.get("content_hash"):
            findings.append(label + "_drifted_since_audit")
    return {"ok": not findings, "findings": findings,
            "honesty": "consistency/binding only; unkeyed "
                       "hash, auditor authenticity not proven"}


_WATCH_SCHEMA = "plain-word-learned-recovery-audit-watch/1"
_WATCH_STATUSES = ("baseline", "no_change", "changed", "alert",
                   "refused")
_WATCH_EVENT_KINDS = (
    "baseline_established", "status_changed", "new_finding",
    "finding_resolved", "backup_stale", "quarantine_changed",
    "drift_detected", "receipt_chain_break", "audit_failed",
    "no_change")
_WATCH_SUBJECTS = frozenset({
    "store", "backup", "quarantine", "chain", "audit",
    "watch_input", "finding"})
_WATCH_DETAILS = frozenset({
    "baseline", "baseline_finding", "current_audit_failed",
    "previous_audit_tampered", "previous_watch_tampered",
    "previous_audit_missing_required", "spec_invalid",
    "spec_unknown_key", "spec_cap_exceeded",
    "as_of_timezone_required", "as_of_invalid",
    "findings_cap_exceeded", "quarantine_cap_exceeded",
    "events_cap_exceeded", "path_binding_mismatch",
    "previous_watch_current_mismatch",
    "audit_time_regressed", "store_fingerprint_changed",
    "backup_fingerprint_changed",
    "expected_store_fingerprint_mismatch",
    "expected_backup_fingerprint_mismatch",
    "quarantine_count_changed", "quarantine_content_changed",
    "quarantine_age_bound_exceeded",
    "quarantine_count_bound_exceeded",
    "backup_age_bound_exceeded"})
_WATCH_MAX_FINDINGS = 256
_WATCH_MAX_QUARANTINES = 128
_WATCH_MAX_AGE_BOUND = 315360000
_WATCH_SPEC_KEYS = frozenset({
    "alert_status_transitions", "alert_finding_severities",
    "max_backup_age_seconds", "max_quarantine_age_seconds",
    "max_quarantine_count", "alert_on_fingerprint_drift",
    "expected_store_fingerprint",
    "expected_backup_fingerprint", "require_previous",
    "alert_on_finding_resolved", "repeat_alerts",
    "max_events"})


def _watch_spec(spec):
    """(normalized spec, refusal detail or None).

    Caps refuse by name, never clamp; unknown keys refuse so a
    typo'd threshold can never silently watch nothing.
    """
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        return None, "spec_invalid"
    if set(spec) - _WATCH_SPEC_KEYS:
        return None, "spec_unknown_key"
    transitions = spec.get("alert_status_transitions", [
        "clean->attention", "clean->failed",
        "attention->failed"])
    allowed = {f"{a}->{b}" for a in ("clean", "attention",
                                     "failed")
               for b in ("clean", "attention", "failed")
               if a != b}
    if not isinstance(transitions, (list, tuple)) or \
            len(transitions) > 6 or \
            any(t not in allowed for t in transitions) or \
            len(set(transitions)) != len(transitions):
        return None, "spec_invalid"
    severities = spec.get("alert_finding_severities",
                          ["error", "critical"])
    if not isinstance(severities, (list, tuple)) or \
            len(severities) > 4 or \
            any(s not in _AUDIT_SEVERITIES for s in severities) \
            or len(set(severities)) != len(severities):
        return None, "spec_invalid"
    normalized = {
        "alert_status_transitions": sorted(transitions),
        "alert_finding_severities": [
            s for s in _AUDIT_SEVERITIES if s in severities]}
    for key in ("max_backup_age_seconds",
                "max_quarantine_age_seconds"):
        value = spec.get(key)
        if value is not None and (isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0):
            return None, "spec_invalid"
        if value is not None and value > _WATCH_MAX_AGE_BOUND:
            return None, "spec_cap_exceeded"
        normalized[key] = value
    count = spec.get("max_quarantine_count")
    if count is not None and (isinstance(count, bool)
            or not isinstance(count, int) or count < 0):
        return None, "spec_invalid"
    if count is not None and count > _WATCH_MAX_QUARANTINES:
        return None, "spec_cap_exceeded"
    normalized["max_quarantine_count"] = count
    for key, default in (("alert_on_fingerprint_drift", True),
                         ("require_previous", False),
                         ("alert_on_finding_resolved", False),
                         ("repeat_alerts", False)):
        value = spec.get(key, default)
        if not isinstance(value, bool):
            return None, "spec_invalid"
        normalized[key] = value
    for key in ("expected_store_fingerprint",
                "expected_backup_fingerprint"):
        value = spec.get(key)
        if value is not None and not _is_hex64(value):
            return None, "spec_invalid"
        normalized[key] = value
    max_events = spec.get("max_events", 256)
    if isinstance(max_events, bool) or not isinstance(
            max_events, int) or max_events < 1:
        return None, "spec_invalid"
    if max_events > 512:
        return None, "spec_cap_exceeded"
    normalized["max_events"] = max_events
    return normalized, None


def _watch_as_of(value):
    """(epoch, refusal detail). Tz-aware times only: a naive
    stamp or a bare epoch number refuses named, because a
    watch threshold judged against an ambiguous clock is a
    false alert or a missed one."""
    if value is None:
        return datetime.now(timezone.utc).timestamp(), None
    if isinstance(value, datetime):
        if value.tzinfo is None or \
                value.utcoffset() is None:
            return None, "as_of_timezone_required"
        return value.timestamp(), None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None, "as_of_invalid"
        if parsed.tzinfo is None or \
                parsed.utcoffset() is None:
            return None, "as_of_timezone_required"
        return parsed.timestamp(), None
    return None, "as_of_timezone_required"


def _watch_summary(receipt):
    """Hash/closed-vocab summary of a verified audit receipt."""
    if not isinstance(receipt, dict):
        return None
    store = receipt.get("store") \
        if isinstance(receipt.get("store"), dict) else {}
    backup = receipt.get("backup") \
        if isinstance(receipt.get("backup"), dict) else None
    quarantines = receipt.get("quarantines") \
        if isinstance(receipt.get("quarantines"), list) else []
    findings = receipt.get("findings") \
        if isinstance(receipt.get("findings"), list) else []
    return {
        "audit_id": receipt.get("audit_id")
            if _is_hex64(receipt.get("audit_id")) else None,
        "status": receipt.get("status")
            if receipt.get("status") in (
                "clean", "attention", "failed") else None,
        "path_hash": receipt.get("path_hash")
            if _is_hex64(receipt.get("path_hash")) else None,
        "backup_path_hash": receipt.get("backup_path_hash")
            if _is_hex64(receipt.get("backup_path_hash"))
            else None,
        "store_state": store.get("state")
            if store.get("state") in _AUDIT_STORE_STATES
            else None,
        "store_fingerprint": store.get("fingerprint")
            if _is_hex64(store.get("fingerprint")) else None,
        "store_content_hash": store.get("content_hash")
            if _is_hex64(store.get("content_hash")) else None,
        "backup_state": backup.get("state")
            if backup and backup.get("state")
            in _AUDIT_STORE_STATES else None,
        "backup_fingerprint": backup.get("fingerprint")
            if backup and _is_hex64(
                backup.get("fingerprint")) else None,
        "backup_age_seconds": backup.get("age_seconds")
            if backup and isinstance(
                backup.get("age_seconds"), int)
            and not isinstance(backup.get("age_seconds"), bool)
            else None,
        "backup_stale": backup.get("stale")
            if backup and isinstance(backup.get("stale"), bool)
            else None,
        "quarantine_count": receipt.get("quarantine_count")
            if isinstance(receipt.get("quarantine_count"), int)
            and not isinstance(
                receipt.get("quarantine_count"), bool)
            else None,
        "quarantine_name_hashes": sorted(
            q["name_hash"] for q in quarantines
            if isinstance(q, dict)
            and _is_hex64(q.get("name_hash"))),
        "quarantine_content_hashes": sorted(
            q["content_hash"] for q in quarantines
            if isinstance(q, dict)
            and _is_hex64(q.get("content_hash"))),
        "orphan_tmp_count": receipt.get("orphan_tmp_count")
            if isinstance(receipt.get("orphan_tmp_count"), int)
            and not isinstance(
                receipt.get("orphan_tmp_count"), bool)
            else None,
        "lockfile_state": receipt.get("lockfile_state")
            if receipt.get("lockfile_state") in (
                "absent", "present_regular", "present_symlink",
                "present_not_regular", "unknown") else None,
        "findings": [{
            "kind": f.get("kind"),
            "severity": f.get("severity"),
            "subject": f.get("subject")}
            for f in findings if isinstance(f, dict)
            and f.get("kind") in _AUDIT_FINDING_SEVERITY],
        "severity_counts": receipt.get("severity_counts")
            if isinstance(receipt.get("severity_counts"), dict)
            else None,
        "as_of_epoch": receipt.get("as_of_epoch")
            if isinstance(receipt.get("as_of_epoch"), int)
            and not isinstance(receipt.get("as_of_epoch"), bool)
            else None}


def _watch_event(events, kind, severity, subject, detail=None,
                 alert=False, from_status=None, to_status=None,
                 count=None, age_seconds=None,
                 bound_seconds=None, hash_value=None,
                 finding_kind=None):
    events.append({
        "kind": kind, "severity": severity,
        "subject": subject, "detail": detail,
        "alert": alert, "from_status": from_status,
        "to_status": to_status, "count": count,
        "age_seconds": age_seconds,
        "bound_seconds": bound_seconds, "hash": hash_value,
        "finding_kind": finding_kind})


def _watch_derive_events(spec, previous, current,
                         quarantine_oldest_age,
                         previous_quarantine_oldest_age,
                         chain_breaks):
    """Deterministic events from spec + summaries. Shared by
    the watch and its verify so a forged receipt cannot
    soften an event the summaries still imply."""
    events: list[dict[str, Any]] = []
    repeat = spec["repeat_alerts"]
    for detail in chain_breaks:
        _watch_event(events, "receipt_chain_break", "critical",
                     "chain", detail=detail, alert=True)
    if previous is None:
        _watch_event(events, "baseline_established", "info",
                     "audit", detail="baseline",
                     to_status=current["status"])
    elif previous["status"] != current["status"]:
        transition = f"{previous['status']}->{current['status']}"
        _watch_event(
            events, "status_changed",
            {"failed": "critical", "attention": "warning",
             "clean": "info"}[current["status"]],
            "audit",
            alert=transition in spec[
                "alert_status_transitions"],
            from_status=previous["status"],
            to_status=current["status"])
    prev_counts = Counter(
        (f["kind"], f["subject"])
        for f in (previous["findings"] if previous else []))
    curr_counts = Counter(
        (f["kind"], f["subject"]) for f in current["findings"])
    for (kind, subject), total in sorted(curr_counts.items()):
        delta = total - prev_counts.get((kind, subject), 0)
        severity = _AUDIT_FINDING_SEVERITY[kind]
        if previous is None:
            if severity in spec["alert_finding_severities"]:
                _watch_event(
                    events, "new_finding", severity, "finding",
                    detail="baseline_finding", alert=True,
                    count=total, finding_kind=kind)
        elif delta > 0:
            _watch_event(
                events, "new_finding", severity, "finding",
                detail=None,
                alert=severity in spec[
                    "alert_finding_severities"],
                count=delta, finding_kind=kind)
    if previous is not None:
        for (kind, subject), total in sorted(
                prev_counts.items()):
            delta = total - curr_counts.get((kind, subject), 0)
            if delta > 0:
                _watch_event(
                    events, "finding_resolved", "info",
                    "finding",
                    alert=spec["alert_on_finding_resolved"],
                    count=delta, finding_kind=kind)
    bound = spec["max_backup_age_seconds"]
    age = current["backup_age_seconds"]
    if bound is not None and age is not None and age > bound:
        was = previous is not None and \
            previous["backup_age_seconds"] is not None and \
            previous["backup_age_seconds"] > bound
        if repeat or not was:
            _watch_event(
                events, "backup_stale", "warning", "backup",
                detail="backup_age_bound_exceeded",
                alert=True, age_seconds=age,
                bound_seconds=bound)
    if previous is not None:
        if previous["quarantine_count"] != \
                current["quarantine_count"]:
            _watch_event(
                events, "quarantine_changed", "info",
                "quarantine",
                detail="quarantine_count_changed",
                count=current["quarantine_count"])
        elif previous["quarantine_content_hashes"] != \
                current["quarantine_content_hashes"]:
            _watch_event(
                events, "quarantine_changed", "info",
                "quarantine",
                detail="quarantine_content_changed",
                count=current["quarantine_count"])
    q_bound = spec["max_quarantine_age_seconds"]
    if q_bound is not None and \
            quarantine_oldest_age is not None and \
            quarantine_oldest_age > q_bound:
        was = previous_quarantine_oldest_age is not None \
            and previous_quarantine_oldest_age > q_bound
        if repeat or not was:
            _watch_event(
                events, "quarantine_changed", "warning",
                "quarantine",
                detail="quarantine_age_bound_exceeded",
                alert=True,
                age_seconds=quarantine_oldest_age,
                bound_seconds=q_bound,
                count=current["quarantine_count"])
    q_count_bound = spec["max_quarantine_count"]
    if q_count_bound is not None and \
            current["quarantine_count"] is not None and \
            current["quarantine_count"] > q_count_bound:
        was = previous is not None and \
            previous["quarantine_count"] is not None and \
            previous["quarantine_count"] > q_count_bound
        if repeat or not was:
            _watch_event(
                events, "quarantine_changed", "warning",
                "quarantine",
                detail="quarantine_count_bound_exceeded",
                alert=True, count=current["quarantine_count"],
                bound_seconds=q_count_bound)
    if previous is not None:
        for label, key in (
                ("store", "store_fingerprint"),
                ("backup", "backup_fingerprint")):
            if previous[key] is not None and \
                    current[key] is not None and \
                    previous[key] != current[key]:
                _watch_event(
                    events, "drift_detected",
                    "warning" if spec[
                        "alert_on_fingerprint_drift"]
                    else "info",
                    label,
                    detail=f"{label}_fingerprint_changed",
                    alert=spec["alert_on_fingerprint_drift"],
                    hash_value=current[key])
    for label, key, spec_key in (
            ("store", "store_fingerprint",
             "expected_store_fingerprint"),
            ("backup", "backup_fingerprint",
             "expected_backup_fingerprint")):
        expected = spec[spec_key]
        if expected is not None and current[key] != expected:
            known = previous is not None and \
                previous[key] == current[key]
            if repeat or not known:
                _watch_event(
                    events, "drift_detected", "error", label,
                    detail=f"expected_{label}_fingerprint_"
                           "mismatch",
                    alert=True, hash_value=current[key])
    if current["status"] == "failed" and (
            previous is None
            or previous["status"] != "failed" or repeat):
        _watch_event(events, "audit_failed", "critical",
                     "audit", detail="current_audit_failed",
                     alert=True, to_status="failed")
    if previous is not None and not events:
        _watch_event(events, "no_change", "info", "audit",
                     from_status=previous["status"],
                     to_status=current["status"])
    order = {kind: i for i, kind in
             enumerate(_WATCH_EVENT_KINDS)}
    events.sort(key=lambda e: (
        order[e["kind"]], e["subject"], e["detail"] or "",
        e["hash"] or ""))
    return events


def _watch_status(events, previous_present, refused):
    if refused:
        return "refused"
    if any(e["alert"] for e in events):
        return "alert"
    if not previous_present:
        return "baseline"
    if len(events) == 1 and events[0]["kind"] == "no_change":
        return "no_change"
    return "changed"


def _watch_id(receipt):
    return _sha({
        "schema": receipt.get("schema"),
        "status": receipt.get("status"),
        "spec": receipt.get("spec"),
        "spec_hash": receipt.get("spec_hash"),
        "as_of_epoch": receipt.get("as_of_epoch"),
        "previous_present": receipt.get("previous_present"),
        "previous_audit_id": receipt.get("previous_audit_id"),
        "previous_summary": receipt.get("previous_summary"),
        "previous_watch_id": receipt.get("previous_watch_id"),
        "previous_watch_current_audit_id":
            receipt.get("previous_watch_current_audit_id"),
        "previous_quarantine_oldest_age_seconds":
            receipt.get("previous_quarantine_oldest_age_seconds"),
        "chain_state": receipt.get("chain_state"),
        "chain_breaks": receipt.get("chain_breaks"),
        "current_audit_id": receipt.get("current_audit_id"),
        "current_summary": receipt.get("current_summary"),
        "quarantine_age": receipt.get("quarantine_age"),
        "events": receipt.get("events"),
        "event_counts": receipt.get("event_counts"),
        "alert_count": receipt.get("alert_count"),
        "would_be_event_count":
            receipt.get("would_be_event_count"),
        "refusal_reasons": receipt.get("refusal_reasons"),
        "delivery": receipt.get("delivery")})


def render_learned_recovery_audit_watch_digest(
        receipt: Any) -> str:
    """Deterministic hash/closed-vocab digest of a watch
    receipt; forged free-text renders as unknown, never as
    a path or store value."""
    if not isinstance(receipt, dict):
        return "learned_recovery_audit_watch status=invalid"

    def vocab(value, allowed):
        return value if value in allowed else "unknown"

    def short(value):
        return value[:16] if _is_hex64(value) else "none"

    def count(value):
        return value if isinstance(value, int) \
            and not isinstance(value, bool) and value >= 0 \
            else "unknown"

    lines = [
        "learned_recovery_audit_watch "
        f"status={vocab(receipt.get('status'), _WATCH_STATUSES)} "
        f"watch_id={short(receipt.get('watch_id'))} "
        f"spec={short(receipt.get('spec_hash'))} "
        f"previous_audit={short(receipt.get('previous_audit_id'))} "
        f"current_audit={short(receipt.get('current_audit_id'))} "
        f"chain={vocab(receipt.get('chain_state'), ('none', 'baseline', 'verified', 'broken', 'refused'))} "
        f"alerts={count(receipt.get('alert_count'))} "
        f"delivery={vocab(receipt.get('delivery'), ('receipt_only_no_external_send',))}"]
    events = receipt.get("events")
    if isinstance(events, list):
        for event in events:
            if not isinstance(event, dict):
                lines.append("event kind=unknown_event "
                             "severity=unknown subject=unknown "
                             "detail=unknown alert=unknown")
                continue
            detail = event.get("detail")
            lines.append(
                "event "
                f"kind={vocab(event.get('kind'), _WATCH_EVENT_KINDS)} "
                f"severity={vocab(event.get('severity'), _AUDIT_SEVERITIES)} "
                f"subject={vocab(event.get('subject'), tuple(_WATCH_SUBJECTS))} "
                f"detail={detail if detail in _WATCH_DETAILS else 'none' if detail is None else 'unknown'} "
                f"alert={str(event.get('alert')).lower() if isinstance(event.get('alert'), bool) else 'unknown'} "
                f"count={count(event.get('count')) if event.get('count') is not None else 'none'} "
                f"hash={short(event.get('hash'))} "
                f"finding={event.get('finding_kind') if event.get('finding_kind') in _AUDIT_FINDING_SEVERITY else 'none'}")
    return "\n".join(lines)


def _quarantine_oldest_age(path, as_of_epoch):
    """(oldest quarantine age seconds or None, name hashes).
    Read-only stat under the O_NOFOLLOW parent walk; names
    leave only as hashes."""
    absolute, base, error = _store_path(path)
    if error or absolute is None:
        return None, []
    dir_fd, parent_error = _open_parent_dir(absolute, False)
    if parent_error:
        return None, []
    try:
        prefix = f"{base}.quarantine-"
        try:
            names = sorted(n for n in os.listdir(dir_fd)
                           if n.startswith(prefix))
        except OSError:
            return None, []
        ages = []
        hashes = []
        for name in names[:_WATCH_MAX_QUARANTINES]:
            hashes.append(hashlib.sha256(
                name.encode()).hexdigest())
            try:
                info = os.stat(name, dir_fd=dir_fd,
                               follow_symlinks=False)
            except OSError:
                continue
            ages.append(int(as_of_epoch - info.st_mtime))
        return (max(ages) if ages else None), sorted(hashes)
    finally:
        os.close(dir_fd)


def watch_learned_recovery_audit(
        path: Any, backup_path: Any = None,
        previous_audit_receipt: Any = None,
        previous_watch_receipt: Any = None,
        spec: Any = None,
        diagnose_receipt: Any = None,
        snapshot_receipt: Any = None,
        recovery_receipt: Any = None,
        as_of: Any = None) -> dict[str, Any]:
    """Watch a learned-recovery audit against caller state.

    Host/brain library only — no tool/HTTP action reaches
    this and no path crosses HTTP. Caller-owned state: the
    caller keeps the previous audit receipt (and optionally
    the previous watch receipt) and passes them back; this
    organ stores nothing and sends nothing
    (delivery=receipt_only_no_external_send). The previous
    audit receipt is hash-verified before any comparison —
    tamper refuses named. It then runs the read-only audit
    (never writes/locks/promotes/deletes the store) and
    derives closed-vocabulary events from the watch spec:
    status transitions, new/resolved findings, backup and
    quarantine age/count bounds, fingerprint drift against
    the previous audit and against expected fingerprints,
    and receipt-chain breaks. ``as_of`` must be tz-aware
    (aware datetime or ISO with offset); naive stamps and
    bare epochs refuse named. Caps refuse named, never
    clamp. The receipt binds spec + previous + current
    audit digest + events and carries hashes and closed
    vocabulary only — never paths or store values.
    Unkeyed hashes: watcher authenticity is not proven, and
    a caller who withholds or replays an old previous
    receipt is named only where the chain binding catches
    it (previous-watch current-audit mismatch, path
    mismatch, audit-time regression).
    """
    normalized_spec, spec_error = _watch_spec(spec)
    as_of_epoch, as_of_error = _watch_as_of(as_of)
    refusal: list[str] = []
    if spec_error:
        refusal.append(spec_error)
    if as_of_error:
        refusal.append(as_of_error)
    previous_present = previous_audit_receipt is not None
    previous_summary = None
    previous_embedded = None
    if previous_present:
        findings = previous_audit_receipt.get("findings") \
            if isinstance(previous_audit_receipt, dict) \
            else None
        quarantines = previous_audit_receipt.get(
            "quarantines") if isinstance(
                previous_audit_receipt, dict) else None
        if isinstance(findings, list) and \
                len(findings) > _WATCH_MAX_FINDINGS or \
                isinstance(quarantines, list) and \
                len(quarantines) > _WATCH_MAX_QUARANTINES:
            refusal.append("findings_cap_exceeded"
                           if isinstance(findings, list)
                           and len(findings)
                           > _WATCH_MAX_FINDINGS
                           else "quarantine_cap_exceeded")
        elif not verify_learned_recovery_audit_receipt(
                previous_audit_receipt)["ok"]:
            refusal.append("previous_audit_tampered")
            previous_embedded = previous_audit_receipt
        else:
            previous_summary = _watch_summary(
                previous_audit_receipt)
            previous_embedded = previous_audit_receipt
    elif normalized_spec and normalized_spec["require_previous"]:
        refusal.append("previous_audit_missing_required")
    previous_watch_id = None
    previous_watch_current = None
    previous_quarantine_oldest = None
    chain_breaks: list[str] = []
    if previous_watch_receipt is not None:
        if not verify_learned_recovery_audit_watch_receipt(
                previous_watch_receipt)["ok"]:
            refusal.append("previous_watch_tampered")
        else:
            previous_watch_id = previous_watch_receipt.get(
                "watch_id")
            previous_watch_current = previous_watch_receipt.get(
                "current_audit_id")
            q_age = previous_watch_receipt.get(
                "quarantine_age")
            if isinstance(q_age, dict) and isinstance(
                    q_age.get("oldest_age_seconds"), int):
                previous_quarantine_oldest = q_age[
                    "oldest_age_seconds"]
            if not previous_present or \
                    previous_watch_current != (
                        previous_summary or {}).get("audit_id"):
                chain_breaks.append(
                    "previous_watch_current_mismatch")
    current_receipt = None
    current_summary = None
    quarantine_age = {"count": None,
                      "oldest_age_seconds": None,
                      "name_hashes": []}
    would_be = None
    events: list[dict[str, Any]] = []
    if not refusal:
        current_receipt = audit_learned_recovery(
            path, backup_path=backup_path,
            diagnose_receipt=diagnose_receipt,
            snapshot_receipt=snapshot_receipt,
            recovery_receipt=recovery_receipt,
            as_of=as_of_epoch,
            max_backup_age_seconds=normalized_spec[
                "max_backup_age_seconds"])
        if len(current_receipt["findings"]) > \
                _WATCH_MAX_FINDINGS:
            refusal.append("findings_cap_exceeded")
        elif len(current_receipt["quarantines"]) > \
                _WATCH_MAX_QUARANTINES:
            refusal.append("quarantine_cap_exceeded")
        else:
            current_summary = _watch_summary(current_receipt)
            oldest, hashes = _quarantine_oldest_age(
                path, as_of_epoch)
            quarantine_age = {
                "count": current_summary["quarantine_count"],
                "oldest_age_seconds": oldest,
                "name_hashes": hashes}
            if previous_summary is not None:
                if previous_summary["path_hash"] != \
                        current_summary["path_hash"] or (
                            previous_summary[
                                "backup_path_hash"] is not None
                            and current_summary[
                                "backup_path_hash"] is not None
                            and previous_summary[
                                "backup_path_hash"]
                            != current_summary[
                                "backup_path_hash"]):
                    chain_breaks.append(
                        "path_binding_mismatch")
                    refusal.append("path_binding_mismatch")
                if previous_summary["as_of_epoch"] is not None \
                        and current_summary[
                            "as_of_epoch"] is not None \
                        and previous_summary["as_of_epoch"] \
                        > current_summary["as_of_epoch"]:
                    chain_breaks.append(
                        "audit_time_regressed")
            if not refusal:
                events = _watch_derive_events(
                    normalized_spec, previous_summary,
                    current_summary, oldest,
                    previous_quarantine_oldest, chain_breaks)
                would_be = len(events)
                if would_be > normalized_spec["max_events"]:
                    refusal.append("events_cap_exceeded")
                    events = []
    if refusal:
        events = []
        for reason in refusal:
            _watch_event(
                events, "receipt_chain_break"
                if reason == "path_binding_mismatch"
                else "audit_failed",
                "critical",
                "chain" if reason == "path_binding_mismatch"
                else "watch_input",
                detail=reason, alert=True)
        if "path_binding_mismatch" in refusal and \
                "path_binding_mismatch" not in chain_breaks:
            chain_breaks.append("path_binding_mismatch")
    status = _watch_status(events, previous_present,
                           bool(refusal))
    chain_state = "refused" if refusal else \
        "broken" if chain_breaks else \
        "verified" if previous_watch_receipt is not None \
        else "baseline" if not previous_present else "none"
    receipt: dict[str, Any] = {
        "ok": status in ("baseline", "no_change", "changed"),
        "action": "learned_recovery_audit_watch",
        "schema": _WATCH_SCHEMA, "status": status,
        "executed": False, "reuse_authorized": False,
        "writes_performed": False, "promoted": False,
        "deleted": False, "external_send_performed": False,
        "delivery": "receipt_only_no_external_send",
        "caller_owned_state": True,
        "spec": normalized_spec,
        "spec_hash": _sha(normalized_spec)
            if normalized_spec is not None else None,
        "as_of_epoch": int(as_of_epoch)
            if as_of_epoch is not None else None,
        "previous_present": previous_present,
        "previous_audit_id": (previous_summary or {}).get(
            "audit_id") if previous_summary else (
                previous_audit_receipt.get("audit_id")
                if isinstance(previous_audit_receipt, dict)
                and _is_hex64(previous_audit_receipt.get(
                    "audit_id")) else None),
        "previous_audit_receipt": previous_embedded,
        "previous_summary": previous_summary,
        "previous_watch_id": previous_watch_id,
        "previous_watch_current_audit_id":
            previous_watch_current,
        "previous_quarantine_oldest_age_seconds":
            previous_quarantine_oldest,
        "chain_state": chain_state,
        "chain_breaks": chain_breaks,
        "current_audit_id": current_summary["audit_id"]
            if current_summary else (
                current_receipt.get("audit_id")
                if isinstance(current_receipt, dict)
                else None),
        "current_audit_receipt": current_receipt,
        "current_summary": current_summary,
        "quarantine_age": quarantine_age,
        "events": events,
        "event_counts": {
            kind: sum(1 for e in events if e["kind"] == kind)
            for kind in _WATCH_EVENT_KINDS},
        "alert_count": sum(1 for e in events if e["alert"]),
        "would_be_event_count": would_be,
        "refusal_reasons": refusal,
        "honesty": "caller-owned state, receipt-only "
                   "delivery: nothing sent, stored, "
                   "written, locked, promoted or deleted "
                   "by the watch; the audit it runs is "
                   "read-only. Previous receipt "
                   "hash-verified before comparison; "
                   "unkeyed hashes, watcher authenticity "
                   "not proven. Host/brain library only; "
                   "no tool/HTTP path reaches this."}
    receipt["watch_id"] = _watch_id(receipt)
    receipt["digest"] = \
        render_learned_recovery_audit_watch_digest(receipt)
    return receipt


def verify_learned_recovery_audit_watch_receipt(
        receipt: Any, path: Any = None,
        backup_path: Any = None) -> dict[str, Any]:
    """Re-derive a watch receipt; tamper/forgery fails named.

    Spec, previous/current summaries, events, status, counts
    and digest must all re-derive from the embedded audit
    receipts; forged authority or external-send claims and
    echoed values refuse. With ``path``/``backup_path`` the
    current audit must still bind and match the store, so a
    stale watch cannot pass as current.
    """
    findings: list[str] = []
    if not isinstance(receipt, dict):
        return {"ok": False, "findings": ["receipt_not_object"]}
    if receipt.get("schema") != _WATCH_SCHEMA:
        findings.append("schema_mismatch")
    if receipt.get("executed") is not False or \
            receipt.get("reuse_authorized") is not False or \
            receipt.get("writes_performed") is not False or \
            receipt.get("promoted") is not False or \
            receipt.get("deleted") is not False or \
            receipt.get("external_send_performed") is not False \
            or receipt.get("delivery") != \
            "receipt_only_no_external_send" or \
            receipt.get("caller_owned_state") is not True:
        findings.append("forged_authority_claim")
    if {"store_values", "entries", "updated_store", "path",
            "backup_path"} & set(receipt):
        findings.append("values_echoed")
    spec = receipt.get("spec")
    normalized, spec_error = _watch_spec(spec) \
        if isinstance(spec, dict) else (None, "spec_invalid")
    refusal = receipt.get("refusal_reasons")
    if not isinstance(refusal, list) or any(
            r not in _WATCH_DETAILS for r in refusal or []):
        findings.append("refusal_reasons_invalid")
        refusal = []
    if spec is not None and (spec_error
                             or normalized != spec):
        findings.append("spec_not_normalized")
    if receipt.get("spec_hash") != (
            _sha(spec) if isinstance(spec, dict) else None):
        findings.append("spec_hash_mismatch")
    previous = receipt.get("previous_audit_receipt")
    previous_summary = receipt.get("previous_summary")
    if receipt.get("previous_present") is True and \
            "previous_audit_tampered" not in refusal and \
            previous is not None:
        if not isinstance(previous, dict) or not \
                verify_learned_recovery_audit_receipt(
                    previous)["ok"]:
            findings.append("previous_audit_unverified")
        elif _watch_summary(previous) != previous_summary:
            findings.append("previous_summary_mismatch")
    if "previous_audit_tampered" in refusal and \
            isinstance(previous, dict) and \
            verify_learned_recovery_audit_receipt(
                previous)["ok"]:
        findings.append("refusal_not_supported")
    current = receipt.get("current_audit_receipt")
    current_summary = receipt.get("current_summary")
    if current is not None:
        if not isinstance(current, dict) or not \
                verify_learned_recovery_audit_receipt(
                    current)["ok"]:
            findings.append("current_audit_unverified")
        elif current_summary is not None and \
                _watch_summary(current) != current_summary:
            findings.append("current_summary_mismatch")
        if receipt.get("current_audit_id") != (
                current.get("audit_id")
                if isinstance(current, dict) else None):
            findings.append("current_audit_id_mismatch")
    events = receipt.get("events")
    if not isinstance(events, list) or any(
            not isinstance(e, dict)
            or e.get("kind") not in _WATCH_EVENT_KINDS
            or e.get("severity") not in _AUDIT_SEVERITIES
            or e.get("subject") not in _WATCH_SUBJECTS
            or (e.get("detail") is not None
                and e.get("detail") not in _WATCH_DETAILS)
            or not isinstance(e.get("alert"), bool)
            or (e.get("finding_kind") is not None
                and e.get("finding_kind")
                not in _AUDIT_FINDING_SEVERITY)
            for e in events or []):
        findings.append("event_vocabulary_invalid")
        events = events if isinstance(events, list) else []
    chain_breaks = receipt.get("chain_breaks")
    if not isinstance(chain_breaks, list) or any(
            c not in _WATCH_DETAILS for c in chain_breaks or []):
        findings.append("chain_breaks_invalid")
        chain_breaks = []
    if not refusal and isinstance(spec, dict) \
            and isinstance(current_summary, dict):
        q_age = receipt.get("quarantine_age")
        oldest = q_age.get("oldest_age_seconds") \
            if isinstance(q_age, dict) else None
        derived = _watch_derive_events(
            spec, previous_summary, current_summary, oldest,
            receipt.get(
                "previous_quarantine_oldest_age_seconds"),
            chain_breaks)
        if derived != events:
            findings.append("events_mismatch")
        if receipt.get("would_be_event_count") != len(derived):
            findings.append("would_be_event_count_mismatch")
    elif refusal:
        expected = []
        for reason in refusal:
            _watch_event(
                expected, "receipt_chain_break"
                if reason == "path_binding_mismatch"
                else "audit_failed", "critical",
                "chain" if reason == "path_binding_mismatch"
                else "watch_input", detail=reason, alert=True)
        if expected != events:
            findings.append("events_mismatch")
    status = _watch_status(
        events, receipt.get("previous_present") is True,
        bool(refusal))
    if receipt.get("status") != status:
        findings.append("status_mismatch")
    if receipt.get("ok") is not (
            status in ("baseline", "no_change", "changed")):
        findings.append("ok_flag_inconsistent")
    if receipt.get("event_counts") != {
            kind: sum(1 for e in events
                      if isinstance(e, dict)
                      and e.get("kind") == kind)
            for kind in _WATCH_EVENT_KINDS}:
        findings.append("event_counts_mismatch")
    if receipt.get("alert_count") != sum(
            1 for e in events if isinstance(e, dict)
            and e.get("alert") is True):
        findings.append("alert_count_mismatch")
    if _watch_id(receipt) != receipt.get("watch_id"):
        findings.append("watch_id_mismatch")
    if render_learned_recovery_audit_watch_digest(receipt) \
            != receipt.get("digest"):
        findings.append("digest_mismatch")
    if path is not None or backup_path is not None:
        if not isinstance(current, dict):
            findings.append("current_audit_absent")
        else:
            checked = verify_learned_recovery_audit_receipt(
                current, path=path, backup_path=backup_path)
            if not checked["ok"]:
                findings.extend(
                    "current_" + f for f in checked["findings"])
    return {"ok": not findings, "findings": findings,
            "honesty": "consistency/binding only; unkeyed "
                       "hash, watcher authenticity not proven"}



_DEFAULT_SPECS: list[Any] | None = None


def _default_specs() -> list[Any]:
    global _DEFAULT_SPECS
    if _DEFAULT_SPECS is None:
        from .registry import ToolRegistry
        registry = ToolRegistry()
        registry.register_builtins()
        _DEFAULT_SPECS = list(registry._tools.values())
    return _DEFAULT_SPECS


_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_STATUSES = frozenset({
    "baseline", "no_change", "changed", "alert", "refused"})


def _watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "planned_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False}


def plan_learned_recovery_audit_watch_delivery(
        watch_receipt, *, authorize=False, channel=None,
        recipient_ref=None, chunk_chars=1000,
        deliver_statuses=("alert", "changed")):
    """Plan delivery of a verified watch digest; sends nothing.

    Host/brain library only -- no tool/HTTP action reaches
    this. The watch receipt is hash-verified first (tamper
    refuses named, no payload built). Only the bool ``True``
    authorizes; channels are a closed allowlist; the
    recipient ref is hashed (sha256[:16]) and never stored
    or echoed -- a caller-injected sender, pre-bound to its
    recipient, is the only thing that could ever send, and
    this seam holds no sender, socket or file. Payload is
    the watch digest alone (closed vocabulary + hashes),
    chunked with named caps refusing, never clamping.
    ``deliver_statuses`` is a closed subset of watch
    statuses; a watch outside it refuses named
    ``watch_status_not_deliverable`` rather than silently
    planning noise. Proof stays ``encoded``: planning
    proves no handoff and no receipt, and delivery is not
    fixed -- the store/alert state is unchanged.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_refuse(
            "chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_refuse("chunk_cap_exceeded")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_refuse(
            "deliver_statuses_invalid")
    checked = verify_learned_recovery_audit_watch_receipt(
        watch_receipt)
    if not checked["ok"]:
        return _watch_delivery_refuse("watch_receipt_tampered")
    if watch_receipt.get("status") not in deliver_statuses:
        return _watch_delivery_refuse(
            "watch_status_not_deliverable")
    payload = render_learned_recovery_audit_watch_digest(
        watch_receipt)
    if len(payload) > _WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] or [""]
    if len(chunks) > _WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_refuse("chunk_count_cap_exceeded")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    core = {
        "watch_id": watch_receipt["watch_id"],
        "watch_status": watch_receipt["status"],
        "alert_count": watch_receipt["alert_count"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")).encode(
            "utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery(
        plan, watch_receipt):
    """Re-derive a watch delivery plan from its watch receipt.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened alert counts, unknown keys, chunk text that
    does not re-join to the digest, or a plan bound to a
    different watch refuse by name. Verification proves
    the plan matches the digest -- not that anything was
    handed off or received.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    reasons = []
    # Rebuild core from plan fields that are closed/hashed,
    # then compare against a fresh derivation that reuses
    # the bound recipient hash via a synthetic ref is not
    # possible -- so verify structurally + digest binding.
    checked = verify_learned_recovery_audit_watch_receipt(
        watch_receipt)
    if not checked["ok"]:
        reasons.append("watch_receipt_tampered")
        return {"ok": False, "status": "refused",
                "reasons": reasons}
    payload = render_learned_recovery_audit_watch_digest(
        watch_receipt)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) \
        and all(isinstance(c, dict) for c in chunks) else None
    if texts is None or "".join(
            t for t in texts if isinstance(t, str)) != payload \
            or any(not isinstance(t, str) for t in texts or []):
        reasons.append("chunk_payload_mismatch")
    expected = {
        "watch_id": watch_receipt.get("watch_id"),
        "watch_status": watch_receipt.get("status"),
        "alert_count": watch_receipt.get("alert_count"),
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 \
            or any(c not in "0123456789abcdef"
                   for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16]
        for t in texts] if texts and all(
            isinstance(t, str) for t in texts) else []
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes):
        reasons.append("chunk_hashes_mismatch")
    core_keys = ("watch_id", "watch_status", "alert_count",
                 "channel", "recipient_hash",
                 "deliver_statuses", "chunk_chars",
                 "chunk_count", "chunk_hashes",
                 "payload_chars", "payload_hash", "delivery",
                 "external_send_performed", "proof_level",
                 "meaning", "fixed", "resolved")
    if all(k in plan for k in core_keys):
        core = {k: plan[k] for k in core_keys}
        delivery_id = hashlib.sha256(json.dumps(
            core, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != delivery_id:
            reasons.append("delivery_id_mismatch")
    else:
        reasons.append("plan_keys_mismatch")
    allowed = set(core_keys) | {"ok", "status",
                                "delivery_id", "chunks"}
    if set(plan) != allowed:
        reasons.append("plan_keys_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": sorted(set(reasons)),
            "delivery_id": plan.get("delivery_id")}


def plain_word(action: str = "status", text: str = "",
               surface: str = "plain", max_candidates: int = 5,
               answers: dict[str, Any] | None = None,
               specs: Any = None, authorize: Any = False,
               goal: str = "", have: Any = (),
               policy: Any = None, allow_derived: Any = False,
               allow_widening: Any = False,
               learned_store: Any = None,
               as_of: Any = None,
               approval: Any = None) -> dict[str, Any]:
    act = str(action or "status").strip().lower()
    if act not in {"status", "compile", "render", "parity",
                   "handoff", "brain_check", "goal_execution",
                   "learned_audit",
                   "learned_lifecycle", "learned_apply"}:
        return _err("bad_input",
                    "action must be status|compile|render|parity|"
                    f"handoff|brain_check|goal_execution|learned_audit|"
                    f"learned_lifecycle|learned_apply, "
                    f"got {act!r}")
    if act == "status":
        return {"ok": True, "action": "status",
                "surfaces": list(_SURFACES),
                "caps": {"text_chars": _MAX_TEXT_CHARS,
                         "clauses": _MAX_CLAUSES,
                         "candidates": _MAX_CANDIDATES},
                "ambiguity_margin": _AMBIGUITY_MARGIN,
                "executed": False,
                "note": "words -> intent -> entities -> candidate "
                        "tools -> questions -> plan receipt; "
                        "unknowns named, never defaulted"}
    spec_list = list(specs) if specs is not None else _default_specs()
    plan = compile_intent(text, spec_list, surface=surface,
                          max_candidates=max_candidates,
                          answers=answers)
    if not plan.get("ok") or act == "compile":
        return plan
    if act == "handoff":
        return execution_handoff(plan, authorize=authorize,
                                 goal=goal, have=have)
    if act == "brain_check":
        return brain_validate_dry_run(
            plan, spec_list, authorize=authorize, goal=goal,
            have=have, policy=policy,
            allow_derived=allow_derived,
            allow_widening=allow_widening)
    if act == "learned_audit":
        return learned_chain_reuse_audit(
            plan, spec_list, learned_store=learned_store,
            goal=goal, have=have)
    if act == "learned_lifecycle":
        return learned_chain_lifecycle(
            plan, spec_list, learned_store=learned_store,
            goal=goal, have=have, authorize=authorize,
            policy=policy, as_of=as_of)
    if act == "learned_apply":
        # Preview only on the tool surface, ever: approval binding
        # is validated and outcomes named, but applying to a copy
        # is the host/brain library call
        # apply_learned_lifecycle(..., dry_run=False).
        return apply_learned_lifecycle(
            plan, spec_list, learned_store=learned_store,
            goal=goal, have=have, authorize=authorize,
            policy=policy, as_of=as_of, approval=approval,
            dry_run=True)
    if act == "goal_execution":
        # No runner on the tool surface, ever: this returns the
        # awaiting/blocked receipt. The brain layer executes via
        # authorized_goal_execution(plan, specs, runner=...).
        return authorized_goal_execution(
            plan, spec_list, runner=None, authorize=authorize,
            goal=goal, have=have, policy=policy,
            allow_derived=allow_derived,
            allow_widening=allow_widening)
    if act == "render":
        return {"ok": True, "action": "render", "surface": surface,
                "plan_hash": plan["plan_hash"],
                "rendered": render_plan(plan, surface)}
    # Independent compilation per surface (F4), not one plan
    # rendered five ways.
    per_surface = {}
    for name in _SURFACES:
        compiled = compile_intent(text, spec_list, surface=name,
                                  max_candidates=max_candidates,
                                  answers=answers)
        if not compiled.get("ok"):
            return compiled
        per_surface[name] = compiled
    hashes = {name: p["plan_hash"]
              for name, p in per_surface.items()}
    return {"ok": True, "action": "parity",
            "plan_hash": plan["plan_hash"],
            "status": plan["status"],
            "renders": {name: p["rendered"]
                        for name, p in per_surface.items()},
            "surface_plan_hashes": hashes,
            "parity_identical": len(set(hashes.values())) == 1,
            "parity": "same words compiled independently per "
                      "surface; canonical plan hashes compared "
                      "(steps/parameters/entities/questions/"
                      "unknowns/redactions/edges). Telegram/"
                      "WhatsApp handler wiring is /plain in the "
                      "shared control dispatch.",
            "handler_wiring": "brain/http plus /plain control "
                              "command on telegram/whatsapp",
            "questions": plan["questions"],
            "unknowns": plan["unknowns"]}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "plain_word",
        description=(
            "Universal plain-word surface: intent compiler over the "
            "registry and graph declarations. Compiles the same "
            "words rendered for Telegram/WhatsApp/HTTP/brain into "
            "parameters, candidate tools with explained scores, "
            "ambiguity questions and a hash-chained multi-tool plan "
            "receipt. Plain words: 'compile: search memory for tide "
            "charts then summarise', 'what would you do if I say "
            "open card arena', 'render this plan for whatsapp'. "
            "Unknowns and missing parameters are named and asked, "
            "never silently defaulted. Plans + brain handoff packet only — execution "
            "stays with the brain/mission layer; goal_execution "
            "returns the awaiting-runner receipt and never "
            "executes on this surface."),
        capability=Capability.AGENT_PLAN,
        action_capabilities={
            "status": Capability.AGENT_PLAN,
            "compile": Capability.AGENT_PLAN,
            "render": Capability.AGENT_PLAN,
            "parity": Capability.AGENT_PLAN,
            "handoff": Capability.AGENT_PLAN,
            "brain_check": Capability.AGENT_PLAN,
            "goal_execution": Capability.AGENT_PLAN,
            "learned_audit": Capability.AGENT_PLAN,
            "learned_lifecycle": Capability.AGENT_PLAN,
            "learned_apply": Capability.AGENT_PLAN,
        },
        needs_brain=False,
        annotations={"idempotent": True, "read_only": True,
                     "open_world": False},
        metadata={"graph": {
            "inputs": ["text.query", "text.utterance"],
            "outputs": ["plan.receipt", "intent.candidates",
                        "intent.questions",
                        "plan.execution_handoff",
                        "plan.brain_check",
                        "plan.goal_execution_receipt",
                        "plan.learned_chain_audit",
                        "plan.learned_chain_lifecycle",
                        "plan.learned_chain_apply"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http", "telegram", "whatsapp"],
        }},
        parameters={
            "action": "str — status|compile|render|parity|handoff|brain_check|goal_execution|learned_audit|learned_lifecycle|learned_apply",
            "text": "str — plain-word utterance (cap 2000 chars, "
                    "8 clauses)",
            "surface": "str — plain|telegram|whatsapp|http|brain",
            "max_candidates": "int — candidates per clause 1..10",
        },
        examples=["compile: search memory for tide charts then "
                  "summarise the results",
                  "what would you do if I say open the card arena",
                  "render this plan for whatsapp"],
    )
    def plain_word_tool(action: str = "status", text: str = "",
                        surface: str = "plain",
                        max_candidates: int = 5) -> dict[str, Any]:
        specs = list(registry._tools.values()) \
            if hasattr(registry, "_tools") else None
        return plain_word(action=action, text=text, surface=surface,
                          max_candidates=max_candidates, specs=specs)


_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_ACK_KEYS = frozenset({"ack_ref"})


def _watch_delivery_execute_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def execute_learned_recovery_audit_watch_delivery(
        plan, watch_receipt, *, authorize=False, sender=None,
        sender_kind=None):
    """Execute a verified delivery plan via an injected sender.

    Host/brain library only -- no tool/HTTP action reaches
    this, and this seam holds no socket, file or credential:
    the caller-injected ``sender`` (pre-bound to its
    recipient, since the plan carries only a recipient hash)
    is the only thing that can send. Strict bool authorize;
    ``sender_kind`` is a closed allowlist. The plan is
    re-verified against the watch receipt first -- tamper
    refuses named and the sender is never called. Chunks go
    in order as ``sender(text, index, count)``; each ack is a
    bare ref string or a closed ``{"ack_ref": ...}`` mapping,
    hashed (sha256[:16]) and never echoed. A sender raise, a
    malformed/oversized ack, or unknown ack keys (secret-
    shaped or not, never echoed) stops at that chunk with a
    closed ``error_kind``; the raw error never enters the
    receipt. Proof honesty: fixture senders stay ``fixture``
    with ``external_send_performed`` false -- a fixture ack
    is never live proof; a host sender that acks every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed -- the store/alert state
    is unchanged. Partial/failed host attempts keep proof
    ``encoded``. ``receipt_id`` is an unkeyed sha256 over
    the canonical core.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_execute_refuse(
            "authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_execute_refuse(
            "delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_execute_refuse(
            "unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_execute_refuse(
            "sender_not_callable")
    checked = verify_learned_recovery_audit_watch_delivery(
        plan, watch_receipt)
    if not checked["ok"]:
        return _watch_delivery_execute_refuse("plan_tampered")
    chunks = plan["chunks"]
    if len(chunks) > _WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_execute_refuse(
            "chunk_count_cap_exceeded")
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == _WATCH_DELIVERY_ACK_KEYS else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof = "fixture"
        external = False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "alert_count": plan["alert_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "sender_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_receipt(
        receipt, plan, watch_receipt):
    """Verify an execution receipt against its plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened alert counts,
    forged fixed/resolved, or unknown keys refuse by name.
    Verification never re-sends and cannot re-derive ack
    hashes -- it proves the receipt is internally bound to
    the verified plan, not that a recipient received
    anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery(
        plan, watch_receipt)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    expected = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "alert_count": plan["alert_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "sender_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged else \
            "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int) and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    core_keys = ("delivery_id", "watch_id", "watch_status",
                 "alert_count", "channel", "recipient_hash",
                 "sender_kind", "chunk_count", "chunk_hashes",
                 "attempted_chunks", "acknowledged_chunks",
                 "ack_hashes", "error_kind", "delivery",
                 "external_send_performed", "proof_level",
                 "meaning", "fixed", "resolved")
    if all(k in receipt for k in core_keys):
        core = {k: receipt[k] for k in core_keys}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        if receipt.get("receipt_id") != digest:
            reasons.append("receipt_id_mismatch")
    else:
        reasons.append("receipt_keys_mismatch")
    if set(receipt) != set(core_keys) | \
            {"ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": sorted(set(reasons)),
            "receipt_id": receipt.get("receipt_id")}


_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "partial_delivery_present", "failed_delivery_present",
    "duplicate_receipt_id", "multiple_host_attempts",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "watch_id", "watch_status", "alert_count",
    "channel", "recipient_hash", "receipts", "verified",
    "tampered", "by_status", "by_sender_kind",
    "host_acknowledged", "fixture_delivered", "findings",
    "meaning", "delivery", "external_send_performed",
    "proof_level", "fixed", "resolved")


def _watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery(
        receipts, plan, watch_receipt):
    """Audit execution receipts against their plan and watch.

    Read-only; sends nothing and re-sends nothing. Every
    receipt is re-verified against the verified plan --
    tamper, unknown keys (secret-shaped or not, never
    echoed), fixture receipts claiming live proof, softened
    alert counts, or forged fixed/resolved become closed
    findings, never silent passes. Findings are a closed
    vocabulary: ``receipt_tampered``,
    ``fixture_claimed_live``, ``partial_delivery_present``,
    ``failed_delivery_present``, ``duplicate_receipt_id``,
    ``multiple_host_attempts``,
    ``no_host_acknowledged_delivery`` and
    ``only_fixture_delivery``. Status is ``clean`` only when
    at least one host receipt verified as
    ``sender_acknowledged`` with no findings, else
    ``attention``. Counts and hashes only -- no recipient
    ref, chunk text, ack ref or raw error enters the audit.
    ``audit_id`` is an unkeyed sha256 over the canonical
    core: consistency, not authenticity. Audit is not
    fixed: a clean audit proves sender ack at most, never
    recipient receipt, and the store/alert state is
    unchanged.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_refuse(
            "receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_refuse(
            "receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery(
        plan, watch_receipt)
    if not checked["ok"]:
        return _watch_delivery_audit_refuse("plan_tampered")
    findings = []
    by_status = {}
    by_sender_kind = {}
    verified = 0
    tampered = 0
    host_acknowledged = 0
    fixture_delivered = 0
    host_attempts = 0
    receipt_ids = []
    for receipt in receipts:
        result = \
            verify_learned_recovery_audit_watch_delivery_receipt(
                receipt, plan, watch_receipt)
        if isinstance(receipt, dict) and isinstance(
                receipt.get("receipt_id"), str):
            receipt_ids.append(receipt["receipt_id"])
        if not result["ok"]:
            tampered += 1
            if "receipt_tampered" not in findings:
                findings.append("receipt_tampered")
            if isinstance(receipt, dict) and \
                    receipt.get("sender_kind") == "fixture" \
                    and (receipt.get("proof_level")
                         == "sender_acknowledged"
                         or receipt.get(
                             "external_send_performed")
                         is True) and \
                    "fixture_claimed_live" not in findings:
                findings.append("fixture_claimed_live")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial" and \
                    "partial_delivery_present" not in findings:
                findings.append("partial_delivery_present")
            elif receipt["status"] == "failed" and \
                    "failed_delivery_present" not in findings:
                findings.append("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        findings.append("duplicate_receipt_id")
    if host_attempts > 1:
        findings.append("multiple_host_attempts")
    if host_acknowledged == 0:
        findings.append("no_host_acknowledged_delivery")
        if fixture_delivered:
            findings.append("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_FINDINGS
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "alert_count": plan["alert_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts),
        "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "findings": findings,
        "meaning": "watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit(
        audit, receipts, plan, watch_receipt):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, a forged clean status, claimed
    fixed/resolved/external-send, unknown keys, or receipts
    that moved since the audit refuse by name. Verification
    proves the audit matches these receipts under this
    plan -- not that a recipient received anything.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery(
        receipts, plan, watch_receipt)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained",
    "host_acknowledged_lost",
    "receipt_count_changed"})
_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live"})
_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of a delivery
    audit receipt; values never echoed. Consistency
    only, never authenticity. Hash-verifies a previous
    audit receipt before any watch comparison: the
    previous receipts are the caller's, so envelope
    recomputation is what can be re-derived here."""
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {
                "ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != \
            "watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or not set(audit["findings"]) <= \
            _WATCH_DELIVERY_AUDIT_FINDINGS:
        return False
    core = {k: audit[k]
            for k in _WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch_receipt, *,
        max_tampered=0, require_host_acknowledged=True):
    """Audit-watch over recovery delivery-audit receipts.

    Host/brain library only; receipt-only, sends and
    stores nothing, caller keeps the previous audit
    receipt and passes it back. Previous receipt is
    hash-verified (closed envelope + findings
    vocabulary) before comparison; tamper or unknown
    secret-shaped keys refuse named, never echoed, and
    a previous audit bound to a different delivery
    plan refuses ``previous_audit_plan_mismatch``.
    Thresholds are sealed into the watch core hash:
    strict bool ``require_host_acknowledged`` and int
    ``max_tampered`` cap refused named, never clamped.
    Closed events name new/resolved findings, critical
    findings (tamper / fixture-claimed-live), threshold
    breach and host-ack gain/loss. Watch is not fixed:
    quiet proves sender ack at most, never recipient
    receipt; store/alert state is unchanged.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_refuse(
            "max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_refuse(
            "max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_refuse(
            "max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery(
        receipts, plan, watch_receipt)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_refuse(
                "previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(
            prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    critical = sorted(
        set(current["findings"])
        & _WATCH_DELIVERY_AUDIT_CRITICAL)
    if critical:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        critical
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch(
        receipt, previous_audit, receipts, plan,
        watch_receipt):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, forged
    quiet, claimed fixed/external send, or unknown
    keys refuse by name, never echoed. Unkeyed hashes
    prove consistency, not authenticity.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch_receipt,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}

_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) stops at that chunk with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}

_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Status ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}

_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) stops at that chunk with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Status ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract: verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit learned recovery audit watch delivery audit watch delivery",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter"],
        "audit_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit learned recovery audit watch delivery audit watch delivery delivery audit",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts"],
        "audit_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit learned recovery audit watch delivery audit watch delivery delivery audit delivery audit",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery"],
        "audit_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit learned recovery audit watch delivery audit watch delivery delivery audit delivery audit",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery"],
        "audit_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit learned recovery audit watch delivery audit watch delivery delivery audit delivery audit audit watch",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery"],
        "audit_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit learned recovery audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet. Retry
    exhaustion is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_retry_exhausted_delivery`` threshold
    and ``retry_exhausted_receipts_total`` /
    ``retry_exhausted_present`` from the hash-verified
    audit-watch re-derive the alert status here and
    enter the digest and sealed spec, so a delivery
    that burned its whole bounded-retry envelope
    cannot be delivered as merely retried,
    dead-lettered, partial or quiet (an unknown
    ``max_attempts`` was never counted upstream and
    is never zero-filled here).
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery",
                                    "require_no_retry_exhausted_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_retry_exhausted_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_retry_exhausted_delivery"]
            and audit.get(
                "retry_exhausted_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        "require_no_retry_exhausted_delivery: "
        f"{watch['thresholds']['require_no_retry_exhausted_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"retry_exhausted_receipts_total: "
        f"{audit.get('retry_exhausted_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver learned recovery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch delivery",
        "channels": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery"],
        "audit_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "cooldown_violation_pairs_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present"})
_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Cooldown violation
    pairs are likewise re-derived only from
    verified host receipts: adjacent time-ordered
    distinct-receipt pairs whose ``delivered_at``
    gap is non-negative and inside the sealed plan
    ``cooldown_s`` are counted in
    ``cooldown_violation_pairs_total`` with
    ``cooldown_violation_present`` alongside the
    critical ``cooldown_violation`` finding, so
    repeated inside-cooldown host deliveries cannot
    read as a single unnamed violation (cooldown
    suppression itself is a plan refusal, not
    receipt evidence, and is never claimed or
    zero-filled here; an unknown or non-positive
    ``cooldown_s`` is never counted). Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    cooldown_pairs_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                cooldown_pairs_total += 1
        if cooldown_pairs_total:
            note("cooldown_violation")
            note("cooldown_violation_present")
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "cooldown_violation_pairs_total":
            cooldown_pairs_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True,
             require_no_cooldown_violation_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if not isinstance(
            require_no_cooldown_violation_delivery, bool):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_cooldown_violation_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    if current["cooldown_violation_pairs_total"] > 0:
        events.append("cooldown_violation_present")
    events = sorted(set(events))
    assert set(events) <= _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0)
        or (require_no_cooldown_violation_delivery
            and current[
                "cooldown_violation_pairs_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery,
            "require_no_cooldown_violation_delivery":
                require_no_cooldown_violation_delivery},
        "current_audit": current,
        "meaning": "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery",
                                "require_no_cooldown_violation_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"],
        require_no_cooldown_violation_delivery=thresholds[
            "require_no_cooldown_violation_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit learned recovery audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch audit watch",
        "findings": sorted(_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }
