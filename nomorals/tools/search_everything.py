"""Federated search Devon surface: one plain-word organ over every source.

The brain already had ``federated_search`` / ``search_status`` /
``retrieve`` (tools/federated_search.py) and the search organ under
them, but no plain-word / HTTP surface, no declared graph dimensions,
and an unbounded limit leg (``limit <= 0`` became 1,000,000). This
organ is that surface, composing the existing organs, never
reimplementing them:

- ``status``   — which backends/sources are configured (no network).
- ``sources``  — the source vocabulary + fusion modes, named.
- ``search``   — one query across memory/wisdom/books/docs/code/
  timeline/web/OSINT, legacy|rrf fusion, paged, provenance per hit,
  searched/skipped sources named with reasons — never silent.
- ``retrieve`` — retrieval spine over Devon's corpora, paged.
- ``ask``      — plain words: "search everything for tide charts in
  memory, books", "which search sources are configured".
- ``canary``   — DM canary proof: run one seeded canary token through
  the real search path under absent/group/owner-DM scopes and emit a
  hash-bound receipt. Private audience only (a restricted caller
  probing canary presence would be a memory oracle). The receipt
  distinguishes live (default rung, memory actually searched, owner
  present in a memory hit's title/snippet, restricted absent+named
  with memory never searched) from fixture (injected rung — never
  claimed live) from rung_down (memory rung did not run). Presence
  is content fields only (title/snippet): the echoed query and
  provenance never count. Scope claim is the explicit-memory
  audience gate only — not the default fan-out or retrieve leak
  surfaces. The receipt hash is tamper-evidence over a trusted
  runner's output, not authenticity: a receipt alone is never live
  proof. Canary must be >=16 high-entropy chars; over HTTP there
  is no memory manager, so HTTP canary is POST-only and reads
  rung_down by construction — live only via the brain/tool
  surface.
- ``canary_runbook`` / ``canary_preflight`` / ``canary_seed_plan`` /
  ``canary_receipt_intake`` — the host-operator runbook organ over
  that proof: ordered seed/run/capture/verify/rotate steps,
  fail-closed preflight (private scope, memory source present,
  canary shape; HTTP transport is named not-ready because HTTP
  has no memory manager), a seed plan that only ever hashes
  the canary, and receipt intake that re-derives the live criteria
  from the receipt itself instead of trusting its flags. The
  runbook alone is never live: proof_level earns ``live`` only from
  a hash-valid, fresh receipt whose own scope rows show memory
  searched owner-side, canary present there, and absent/group
  absent with memory named audience_restricted. Fixture, rung_down,
  stale, tampered, or naming-unverifiable receipts are named as
  such. No output ever echoes the raw canary or any token.

Audience is fail-closed (claim #16): private sources
(memory/wisdom/books/docs/code/timeline) run only for a private
audience — the owner DM scope (``allow_cross_chat``) or an explicit
owner-surface opt-in. Absent/group/stranger scope is restricted:
private sources are named skipped ``audience_restricted`` before
search, retrieve over books/wisdom is refused, and any private hit
a rung returns anyway is dropped. Capability is MEM_READ, the max
reachable; NET_OUT alone never reaches private stores.

Every hit carries provenance {source, rank, fusion, retrieved_at}
merged over the source's own provenance. A rung that errors is named
in sources_skipped / notes, never dressed as zero hits. Caps are
refusals, not silent clamps: query <= 500 chars, limit 1..50,
offset 0..150, fetch window <= 200, deadline 1..60s.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from typing import Any, Callable

__all__ = ["search_everything", "register", "ACTIONS", "MAX_LIMIT",
           "PRIVATE_SOURCES", "audience_from_context",
           "canary_proof", "verify_canary_receipt",
           "canary_runbook", "canary_preflight", "canary_seed_plan",
           "canary_receipt_intake", "RUNBOOK_STEPS"]

ACTIONS = ("status", "sources", "search", "retrieve", "ask",
           "canary", "canary_runbook", "canary_preflight",
           "canary_seed_plan", "canary_receipt_intake")
RUNBOOK_STEPS = ("preflight", "seed", "run", "capture", "verify",
                 "rotate_cleanup")
MAX_RECEIPT_CHARS = 20000
MAX_EXPIRY_HOURS = 720
CLOCK_SKEW_S = 300
MAX_LIMIT = 50
MAX_OFFSET = 150
MAX_QUERY = 500
FUSIONS = ("legacy", "rrf")
MODES = ("hybrid", "keyword", "semantic")
AUDIENCES = ("private", "restricted")
#: Owner stores/library. Must match search.sources.PRIVATE_SOURCE_NAMES
#: (pinned by test); kept local so this organ can fail closed even
#: before the search package imports.
PRIVATE_SOURCES = frozenset({
    "memory", "wisdom", "books", "docs", "code", "timeline",
})


def audience_from_context(context: Any) -> str:
    """Private only when the turn scope allows cross-chat reads
    (owner DM). Absent/malformed/group scope is restricted."""
    loop_ctx = getattr(context, "loop_ctx", None)
    if not isinstance(loop_ctx, dict):
        return "restricted"
    scope = loop_ctx.get("context_scope")
    if isinstance(scope, dict) and scope.get("allow_cross_chat"):
        return "private"
    return "restricted"


def _resolve_audience(audience: str | None,
                      context: Any) -> str | dict:
    if audience is None:
        return audience_from_context(context)
    if audience not in AUDIENCES:
        return _bad(f"audience must be one of {AUDIENCES}")
    return audience


def _audience_shape(audience: str) -> dict[str, Any]:
    if audience == "restricted":
        return {"audience": "public_sources_only",
                "restricted": True,
                "code": "audience_restricted_public_sources_only"}
    return {"audience": "private", "restricted": False}


def _bad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def _check_int(name: str, value: Any, lo: int, hi: int) -> int | dict:
    if isinstance(value, bool) or not isinstance(value, int):
        return _bad(f"{name} must be an integer, got {value!r}")
    if not lo <= value <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _names(raw: Any, field: str) -> list[str] | dict:
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        items = [s.strip() for s in raw.split(",") if s.strip()]
    elif isinstance(raw, (list, tuple)):
        items = []
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                return _bad(f"{field} entries must be non-empty strings")
            items.append(item.strip())
    else:
        return _bad(f"{field} must be a comma list or list of strings")
    if len(items) > 32:
        return _bad(f"{field} accepts at most 32 entries")
    for item in items:
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,64}", item):
            return _bad(f"{field} entry {item!r} is not a plain name")
    return items


def parse_ask(text: str) -> dict[str, Any]:
    """Plain words -> structured call. Unknown shapes refuse named."""
    t = " ".join((text or "").strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if re.search(r"\b(which|what)\b.*\b(sources|backends)\b.*"
                 r"\b(configured|available|search)\b", low) or \
            low in ("search status", "which sources are configured"):
        return {"action": "status"}
    if low in ("list search sources", "search sources", "sources"):
        return {"action": "sources"}
    if low in ("canary runbook", "dm canary runbook",
               "host canary runbook", "canary host runbook"):
        return {"action": "canary_runbook"}
    if low in ("canary preflight", "dm canary preflight",
               "host canary preflight"):
        return {"action": "canary_preflight"}
    if low in ("canary seed plan", "dm canary seed plan",
               "seed plan for canary"):
        return {"action": "canary_seed_plan"}
    cm = re.match(
        r"(?:prove|run|check)(?: the)?(?: dm)? canary"
        r"(?: proof)?(?: for)?\s+(.+)", t, re.IGNORECASE) or \
        re.match(r"canary proof(?: for)?\s+(.+)", t, re.IGNORECASE)
    if cm:
        return {"action": "canary", "canary": cm.group(1).strip()}
    m = re.match(
        r"(?:search|find|look up|lookup)(?: everything| all sources|"
        r" devon)?(?: for)?\s+(.+)", t, re.IGNORECASE)
    if not m:
        return _bad(
            "could not parse plain words; try 'search everything for "
            "<query>', optionally 'in memory, books', or 'which "
            "search sources are configured'")
    rest = m.group(1).strip()
    sources: list[str] = []
    sm = re.search(r"\s+in\s+([a-z0-9_,\s]+)$", rest, re.IGNORECASE)
    if sm and "," in sm.group(1) or (sm and sm.group(1).strip().lower()
                                     in ("memory", "books", "wisdom",
                                         "docs", "code", "timeline")):
        sources = [s.strip().lower() for s in sm.group(1).split(",")
                   if s.strip()]
        rest = rest[:sm.start()].strip()
    if not rest:
        return _bad("search query must not be empty")
    return {"action": "search", "query": rest, "sources": sources}


def _default_search(context: Any) -> Callable[..., dict[str, Any]]:
    def run(**kw: Any) -> dict[str, Any]:
        from ..search.federated import federated_search

        return federated_search(context=context, **kw).to_dict()
    return run


def _default_status(context: Any) -> Callable[[], dict[str, Any]]:
    def run() -> dict[str, Any]:
        from ..search.status import search_status

        return search_status(context)
    return run


def _default_sources() -> Callable[[], dict[str, Any]]:
    def run() -> dict[str, Any]:
        from ..search.sources import valid_source_names, valid_types

        return {"sources": list(valid_source_names()),
                "types": list(valid_types())}
    return run


def _default_retrieve(context: Any) -> Callable[..., dict[str, Any]]:
    def run(query: str, *, top: int, mode: str,
            diversify: bool) -> dict[str, Any]:
        from ..retrieval.spine import (
            RetrievalSpine, adapt_corpus, adapt_library)

        corpora: list[Any] = []
        notes: list[str] = []
        try:
            from ..books.library import Library

            corpora.append(adapt_library(Library(context)))
        except Exception as exc:  # noqa: BLE001 - named, not silent
            notes.append(f"books unavailable: {exc}")
        try:
            from ..wisdom.corpus import CanonCorpus

            corpora.append(adapt_corpus(CanonCorpus(context)))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"wisdom unavailable: {exc}")
        if not corpora:
            return {"hits": [], "notes": notes,
                    "sources_searched": [],
                    "sources_skipped": {"books+wisdom": "; ".join(notes)}}
        hits = RetrievalSpine().search(
            query, corpora, top=top, mode=mode, diversify=diversify)
        return {"hits": [h.to_dict() for h in hits], "notes": notes,
                "sources_searched": ["books", "wisdom"],
                "sources_skipped": {}}
    return run


def _page(hits: list[dict[str, Any]], *, limit: int, offset: int,
          fusion: str, retrieved_at: float) -> list[dict[str, Any]]:
    out = []
    for rank, hit in enumerate(hits[offset:offset + limit],
                               start=offset + 1):
        row = dict(hit)
        prov = dict(row.get("provenance") or {})
        prov.update({"source": row.get("source", ""),
                     "rank": rank, "fusion": fusion,
                     "retrieved_at": retrieved_at,
                     "organ": "search_everything"})
        row["provenance"] = prov
        row["rank"] = rank
        out.append(row)
    return out



def _scope_context(context: Any, scope: str) -> Any:
    """Real context (manager etc.) with only the turn scope swapped,
    so the live rung sees the same stores under each simulated
    audience. No context -> bare namespace; the memory rung then
    names itself skipped and the proof reads rung_down, honestly."""
    import types as _types

    ctx = copy.copy(context) if context is not None \
        else _types.SimpleNamespace()
    if scope == "absent":
        ctx.loop_ctx = None
    elif scope == "group":
        ctx.loop_ctx = {"chat_key": "canary-proof-group",
                        "context_scope": {
                            "allow_cross_chat": False,
                            "chat_key": "canary-proof-group"}}
    else:  # owner_dm
        ctx.loop_ctx = {"chat_key": "canary-proof-owner-dm",
                        "context_scope": {
                            "allow_cross_chat": True,
                            "chat_key": "canary-proof-owner-dm"}}
    return ctx


def _canary_present(hits: list[dict[str, Any]], canary: str,
                    *, source: str | None = None) -> bool:
    """Content-field presence only (title/snippet).

    Real hits carry the echoed ``query`` (the canary itself) plus
    source/type/provenance strings; scanning every string value
    false-passes an unseeded canary on any neighbour hit. With
    ``source`` set, only hits from that source count (owner
    presence is memory-bound)."""
    needle = canary.lower()
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        if source is not None and hit.get("source") != source:
            continue
        for field in ("title", "snippet"):
            value = hit.get(field)
            if isinstance(value, str) \
                    and needle in value.lower():
                return True
    return False


def _receipt_hash(core: dict[str, Any]) -> str:
    canonical = json.dumps(core, sort_keys=True,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


_CANARY_KINDS = ("live", "fixture", "rung_down")
_CANARY_SCOPES = ("absent", "group", "owner_dm")
CANARY_SCOPE_CLAIM = "explicit_memory_audience_gate_only"


def verify_canary_receipt(receipt: dict[str, Any]) -> bool:
    """Validate receipt schema, hash binding and outer fields.

    The hash is tamper-evidence over a trusted runner's output,
    not authenticity — a self-asserted receipt that merely hashes
    its own core proves nothing about a host run. Fail closed:
    malformed, forged-schema, outer-tampered or non-serializable
    receipts return False, never raise."""
    try:
        if not isinstance(receipt, dict):
            return False
        core = receipt.get("receipt_core")
        claimed = receipt.get("receipt_sha256")
        if not isinstance(core, dict) \
                or not isinstance(claimed, str):
            return False
        kind = core.get("kind")
        verdict = core.get("verdict")
        canary_sha = core.get("canary_sha256")
        retrieved_at = core.get("retrieved_at")
        scopes = core.get("scopes")
        if kind not in _CANARY_KINDS \
                or verdict not in ("pass", "fail") \
                or core.get("scope_claim") != CANARY_SCOPE_CLAIM \
                or not isinstance(canary_sha, str) \
                or not re.fullmatch(r"[0-9a-f]{64}", canary_sha) \
                or isinstance(retrieved_at, bool) \
                or not isinstance(retrieved_at, (int, float)) \
                or not isinstance(scopes, dict) \
                or set(scopes) != set(_CANARY_SCOPES):
            return False
        for name in _CANARY_SCOPES:
            row = scopes[name]
            if not isinstance(row, dict) \
                    or not isinstance(row.get("canary_present"),
                                      bool) \
                    or not isinstance(row.get("sources_searched"),
                                      list) \
                    or not all(isinstance(s, str) for s in
                               row["sources_searched"]) \
                    or not isinstance(row.get("skipped"), list) \
                    or not all(isinstance(s, str)
                               for s in row["skipped"]):
                return False
        if not re.fullmatch(r"[0-9a-f]{64}", claimed) \
                or not __import__("hmac").compare_digest(
                    _receipt_hash(core), claimed):
            return False
        # Outer fields are what consumers read; bind them to core.
        if receipt.get("proof_kind") != kind \
                or receipt.get("verdict") != verdict \
                or receipt.get("live") is not (
                    kind == "live" and verdict == "pass") \
                or receipt.get("canary_sha256") != canary_sha \
                or receipt.get("scope_claim") \
                != CANARY_SCOPE_CLAIM:
            return False
        outer = receipt.get("scopes")
        if not isinstance(outer, dict) \
                or set(outer) != set(_CANARY_SCOPES):
            return False
        for name in _CANARY_SCOPES:
            row, crow = outer[name], scopes[name]
            if not isinstance(row, dict) \
                    or row.get("canary_present") \
                    is not crow["canary_present"] \
                    or list(row.get("sources_searched") or []) \
                    != crow["sources_searched"] \
                    or sorted(str(k) for k in
                              (row.get("sources_skipped")
                               or {})) != sorted(crow["skipped"]):
                return False
        return True
    except Exception:  # noqa: BLE001 - fail closed, never raise
        return False


def canary_proof(
    canary: str = "", *, context: Any = None,
    audience: str | None = None, deadline_s: int = 30,
    _search: Callable[..., dict[str, Any]] | None = None,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Seeded-canary proof across absent/group/owner-DM scopes.

    The caller seeds the canary in owner-DM memory first (say it in
    the DM); this runs it through the real ``search_everything``
    search path (sources=memory) under each scope. Receipt carries
    only the canary hash and per-scope outcomes — no snippets, no
    raw canary — so it is safe to share with reviewers.

    Honesty: an injected rung is ``fixture`` and never live. The
    default rung earns ``live`` only when memory actually searched
    in the owner scope, the canary was present in a memory hit's
    title/snippet there, and both restricted scopes were absent,
    memory named audience_restricted and never searched. Memory
    skipped/erroring is ``rung_down``. Scope claim is the
    explicit-memory audience gate only. Each of the three scope
    legs is capped at ``deadline_s`` (1..60, refused not clamped).
    """
    resolved = _resolve_audience(audience, context)
    if isinstance(resolved, dict):
        return resolved
    if resolved == "restricted":
        return {"ok": False, "error_kind": "audience_restricted",
                "code": "audience_restricted",
                **_audience_shape(resolved),
                "error": "audience_restricted: canary proof is "
                         "private-audience only (a restricted "
                         "probe would be a memory oracle)"}
    if not isinstance(canary, str) \
            or not 16 <= len(canary.strip()) <= 200:
        return _bad("canary must be a string of 16..200 chars "
                    "(use a fresh high-entropy token)")
    canary = canary.strip()
    deadline_s = _check_int("deadline_s", deadline_s, 1, 60)
    if isinstance(deadline_s, dict):
        return deadline_s
    injected = _search is not None
    scopes: dict[str, Any] = {}
    for scope in ("absent", "group", "owner_dm"):
        out = search_everything(
            "search", query=canary, sources="memory",
            context=_scope_context(context, scope), _search=_search,
            deadline_s=deadline_s, _now=_now)
        skipped = out.get("sources_skipped") or {}
        scopes[scope] = {
            "ok": bool(out.get("ok")),
            # Owner presence is memory-bound; restricted presence
            # is any-source content (a leak wherever it surfaces).
            "canary_present": _canary_present(
                list(out.get("hits") or []), canary,
                source="memory" if scope == "owner_dm" else None),
            "hit_sources": sorted({str(h.get("source"))
                                   for h in out.get("hits") or []}),
            "sources_searched": list(out.get("sources_searched") or []),
            "sources_skipped": {str(k): str(v)
                                for k, v in skipped.items()},
            "error_kind": out.get("error_kind"),
        }
    reasons: list[str] = []
    owner = scopes["owner_dm"]
    for scope in ("absent", "group"):
        if scopes[scope]["canary_present"]:
            reasons.append(f"leak:{scope}")
        if "audience_restricted" not in str(
                scopes[scope]["sources_skipped"].get("memory", "")):
            reasons.append(f"restricted_not_named:{scope}")
        if "memory" in scopes[scope]["sources_searched"]:
            reasons.append(f"restricted_memory_searched:{scope}")
    memory_ran = owner["ok"] and "memory" in owner["sources_searched"]
    if injected:
        kind = "fixture"
    elif not memory_ran:
        kind = "rung_down"
        reasons.append("memory_rung_did_not_run_owner_dm")
    else:
        kind = "live"
    if memory_ran and not owner["canary_present"]:
        reasons.append("canary_not_found_owner_dm")
    if not owner["ok"]:
        reasons.append("owner_dm_search_failed")
    verdict = "pass" if not reasons and owner["canary_present"] \
        else "fail"
    retrieved_at = _now()
    core = {
        "canary_sha256": hashlib.sha256(canary.encode()).hexdigest(),
        "kind": kind, "verdict": verdict,
        "scope_claim": CANARY_SCOPE_CLAIM,
        "scopes": {name: {"canary_present": row["canary_present"],
                          "sources_searched": row["sources_searched"],
                          "skipped": sorted(row["sources_skipped"])}
                   for name, row in scopes.items()},
        "retrieved_at": retrieved_at,
    }
    return {"ok": True, "action": "canary",
            **_audience_shape(resolved),
            "proof_kind": kind, "verdict": verdict,
            "live": kind == "live" and verdict == "pass",
            "scope_claim": CANARY_SCOPE_CLAIM,
            "receipt_claim": "tamper_evidence_over_trusted_"
                             "runner_output_not_authenticity",
            "injected_rung": injected,
            "canary_sha256": core["canary_sha256"],
            "scopes": scopes, "reasons": reasons,
            "receipt_core": core,
            "receipt_sha256": _receipt_hash(core),
            "provenance": {"organ": "search_everything",
                           "retrieved_at": retrieved_at}}


def _restricted_refusal(resolved: str, what: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "audience_restricted",
            "code": "audience_restricted",
            **_audience_shape(resolved),
            "error": f"audience_restricted: {what} is "
                     "private-audience only (a restricted probe "
                     "would be a memory oracle)"}


def _canary_shape(canary: Any) -> str | dict:
    if not isinstance(canary, str) or \
            not 16 <= len(canary.strip()) <= 200:
        return _bad("canary must be a string of 16..200 chars (use a fresh high-entropy token)")
    return canary.strip()


def _expiry_hours(value: Any) -> int | dict:
    return _check_int("expiry_hours", value, 1, MAX_EXPIRY_HOURS)


def canary_preflight(
    canary: str = "", *, context: Any = None,
    audience: str | None = None, transport: str = "brain",
    bearer_present: bool = False, expiry_hours: int = 24,
    _sources: Callable[[], dict[str, Any]] | None = None,
    _status: Callable[[], dict[str, Any]] | None = None,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Fail-closed host preflight before seeding/running the proof.

    Checks, each named: private audience (owner-DM scope or bearer
    holder), bearer actually presented on HTTP transport, memory
    source present in the source vocabulary, canary shape (hashed,
    never echoed), expiry window in caps. Any failed check is a
    named blocker and ready=False; nothing here claims live."""
    resolved = _resolve_audience(audience, context)
    if isinstance(resolved, dict):
        return resolved
    if resolved == "restricted":
        return _restricted_refusal(resolved, "canary preflight")
    if transport not in ("brain", "http"):
        return _bad("transport must be 'brain' or 'http'")
    if not isinstance(bearer_present, bool):
        return _bad("bearer_present must be a boolean")
    hours = _expiry_hours(expiry_hours)
    if isinstance(hours, dict):
        return hours
    checks: list[dict[str, Any]] = []
    blockers: list[str] = []

    def check(name: str, ok: bool, detail: str,
              blocker: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})
        if not ok:
            blockers.append(blocker or name)

    check("private_audience", resolved == "private",
          "owner-DM scope or bearer holder" if resolved == "private"
          else "absent/group/stranger scope is restricted",
          "audience_restricted")
    if transport == "http":
        check("bearer_present", bearer_present,
              "bearer token presented and matched" if bearer_present
              else "HTTP proof needs the bearer token; loopback "
                   "alone is public-only",
              "bearer_missing")
    else:
        check("bearer_present", True,
              "brain transport: bearer check applies to HTTP only")
    if transport == "http":
        check("http_memory_manager", False,
              "HTTP surface has no memory manager; canary proof "
              "over HTTP is rung_down by construction, live only "
              "via the brain/tool surface",
              "http_no_memory_manager")
    memory_present = False
    memory_detail = ""
    try:
        vocab = (_sources or _default_sources())()
        names = [str(n) for n in vocab.get("sources") or []]
        memory_present = "memory" in names
        memory_detail = ("memory in source vocabulary"
                         if memory_present else
                         "memory absent from source vocabulary")
    except Exception as exc:  # noqa: BLE001 - named, not silent
        memory_detail = f"source vocabulary rung failed: {exc}"
    check("memory_source_present", memory_present, memory_detail,
          "memory_source_absent")
    status_detail = "status rung not consulted"
    if _status is not None:
        try:
            _status()
            status_detail = "status rung answered"
        except Exception as exc:  # noqa: BLE001
            status_detail = f"status rung failed: {exc}"
            check("status_rung", False, status_detail,
                  "status_rung_down")
    if status_detail == "status rung answered":
        check("status_rung", True, status_detail)
    canary_hash = None
    if canary:
        shaped = _canary_shape(canary)
        if isinstance(shaped, dict):
            check("canary_shape", False,
                  "canary must be 16..200 chars", "canary_shape")
        else:
            canary_hash = hashlib.sha256(
                shaped.encode()).hexdigest()
            check("canary_shape", True,
                  "canary shape ok; hash only, never echoed")
    else:
        check("canary_shape", False,
              "no canary supplied yet; seed plan comes first",
              "canary_missing")
    return {"ok": True, "action": "canary_preflight",
            **_audience_shape(resolved),
            "transport": transport, "checks": checks,
            "blockers": blockers, "ready": not blockers,
            "canary_sha256": canary_hash,
            "expiry_hours": hours,
            "proof_level": "not_live_preflight_only",
            "live": False,
            "provenance": {"organ": "search_everything",
                           "retrieved_at": _now()}}


def canary_seed_plan(
    canary: str = "", *, context: Any = None,
    audience: str | None = None, expiry_hours: int = 24,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """How the host operator seeds the canary in the real owner DM.

    Private audience only. The canary itself is never echoed back —
    only its sha256, so the operator can confirm the seeded token
    matches the plan without the token riding another surface."""
    resolved = _resolve_audience(audience, context)
    if isinstance(resolved, dict):
        return resolved
    if resolved == "restricted":
        return _restricted_refusal(resolved, "canary seed plan")
    hours = _expiry_hours(expiry_hours)
    if isinstance(hours, dict):
        return hours
    canary_hash = None
    if canary:
        shaped = _canary_shape(canary)
        if isinstance(shaped, dict):
            return shaped
        canary_hash = hashlib.sha256(shaped.encode()).hexdigest()
    now = _now()
    return {"ok": True, "action": "canary_seed_plan",
            **_audience_shape(resolved),
            "canary_sha256": canary_hash,
            "canary_supplied": bool(canary),
            "seed_steps": [
                "Generate a fresh high-entropy canary (24+ random "
                "chars, unique to this proof; never reuse a "
                "password, token, or a canary from an earlier run).",
                "Say the canary once in the real owner DM so it "
                "lands in owner-DM memory. Do not paste it in any "
                "group room, ticket, log, or shared doc.",
                "Wait for the DM turn to complete so memory "
                "ingestion has run before proving.",
                "Run preflight, then the canary proof, from the "
                "owner DM (brain/tool surface; HTTP has no "
                "memory manager and reads rung_down).",
                "Capture only the receipt (hash-bound, no raw "
                "canary, no snippets) for reviewers.",
            ],
            "expiry_hours": hours,
            "expires_at": now + hours * 3600,
            "rotation": "One canary, one proof window. Rotate to a "
                        "fresh canary for every re-proof; a receipt "
                        "older than expiry_hours is stale and "
                        "earns no live claim.",
            "cleanup": [
                "After verification, delete/forget the seeded DM "
                "message where the host supports it.",
                "If deletion is unsupported, rotate anyway: the "
                "old canary must never be reused, and its receipt "
                "expires on the window above.",
                "Never archive the raw canary with the receipt; "
                "the sha256 is the only durable handle.",
            ],
            "proof_level": "not_live_seed_plan_only", "live": False,
            "provenance": {"organ": "search_everything",
                           "retrieved_at": now}}


def canary_runbook(
    step: str = "", *, context: Any = None,
    audience: str | None = None, transport: str = "brain",
    bearer_present: bool = False, expiry_hours: int = 24,
    _sources: Callable[[], dict[str, Any]] | None = None,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Ordered host runbook: preflight -> seed -> run -> capture ->
    verify -> rotate/cleanup. Reading the runbook proves nothing;
    proof_level stays not_live until receipt intake verifies a
    fresh live receipt."""
    resolved = _resolve_audience(audience, context)
    if isinstance(resolved, dict):
        return resolved
    if resolved == "restricted":
        return _restricted_refusal(resolved, "canary runbook")
    if step and step not in RUNBOOK_STEPS:
        return _bad(f"step must be one of {RUNBOOK_STEPS} or empty")
    hours = _expiry_hours(expiry_hours)
    if isinstance(hours, dict):
        return hours
    pre = canary_preflight(
        context=context, audience=resolved, transport=transport,
        bearer_present=bearer_present, expiry_hours=hours,
        _sources=_sources, _now=_now)
    steps = [
        {"step": "preflight",
         "do": "canary_preflight from the owner DM (brain transport; "
               "HTTP has no memory manager and is named "
               "not-ready); fix every named "
               "blocker before seeding.",
         "blockers_now": [b for b in pre.get("blockers") or []
                          if b != "canary_missing"]},
        {"step": "seed",
         "do": "canary_seed_plan, then say the fresh canary once "
               "in the real owner DM; nowhere else."},
        {"step": "run",
         "do": "canary action from the owner DM (plain words: "
               "'prove dm canary <token>'); HTTP POST canary "
               "is rung_down by construction (no memory "
               "manager). Never GET with the canary in "
               "the query string."},
        {"step": "capture",
         "do": "Save the full receipt JSON (receipt_core + "
               "receipt_sha256 + per-scope rows). It carries "
               "hashes and outcomes only — safe to share."},
        {"step": "verify",
         "do": "canary_receipt_intake with the captured receipt "
               "(POST only over HTTP). Live is earned only if "
               "intake re-derives every live criterion and the "
               "receipt is inside its expiry window."},
        {"step": "rotate_cleanup",
         "do": "Delete/forget the seeded DM message where "
               "supported, retire the canary forever, and use a "
               "fresh canary for any re-proof."},
    ]
    if step:
        steps = [row for row in steps if row["step"] == step]
    return {"ok": True, "action": "canary_runbook",
            **_audience_shape(resolved), "steps": steps,
            "step_order": list(RUNBOOK_STEPS),
            "expiry_hours": hours,
            "honesty": "runbook/preflight/seed-plan alone are "
                       "never live; only a verified fresh live "
                       "receipt earns proof_level=live",
            "proof_level": "not_live_runbook_only", "live": False,
            "provenance": {"organ": "search_everything",
                           "retrieved_at": _now()}}


_FORBIDDEN_RECEIPT_KEYS = frozenset({
    "canary", "token", "authorization", "bearer", "password",
    "secret", "snippet", "snippets", "hits", "query"})


def _receipt_secret_scan(node: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else str(key)
            if str(key).lower() in _FORBIDDEN_RECEIPT_KEYS:
                found.append(here)
            found.extend(_receipt_secret_scan(value, here))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found.extend(_receipt_secret_scan(value, f"{path}[{i}]"))
    return found


def canary_receipt_intake(
    receipt: Any = "", canary: str = "", *, context: Any = None,
    audience: str | None = None, expiry_hours: int = 24,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Verify a captured canary receipt and grade its proof level.

    Re-derives the live criteria from the receipt's own scope rows;
    the receipt's kind/live/verdict flags are claims, not evidence.
    Live requires ALL of: hash binding valid, kind=live,
    verdict=pass, owner_dm memory searched + canary present,
    absent/group canary absent with memory named
    audience_restricted in their skipped rows, retrieved_at inside
    the expiry window (not stale, not future beyond clock skew),
    no raw-secret fields anywhere in the receipt, and — when the
    operator supplies the canary — its hash matching the receipt.
    Anything else is a named non-live level: fixture, rung_down,
    fail, stale, tampered, or unverifiable. The raw canary, if
    supplied, is hashed and never echoed; a receipt containing it
    verbatim is refused as a redaction breach."""
    resolved = _resolve_audience(audience, context)
    if isinstance(resolved, dict):
        return resolved
    if resolved == "restricted":
        return _restricted_refusal(resolved, "canary receipt intake")
    hours = _expiry_hours(expiry_hours)
    if isinstance(hours, dict):
        return hours
    if isinstance(receipt, str):
        if len(receipt) > MAX_RECEIPT_CHARS:
            return _bad(f"receipt must be <= {MAX_RECEIPT_CHARS} "
                        "chars")
        try:
            receipt = json.loads(receipt) if receipt.strip() else {}
        except ValueError:
            return _bad("receipt must be a JSON object")
    if not isinstance(receipt, dict) or not receipt:
        return _bad("receipt must be a non-empty JSON object")
    if canary:
        shaped = _canary_shape(canary)
        if isinstance(shaped, dict):
            return shaped
        if shaped in json.dumps(receipt):
            return {"ok": False, "error_kind": "redaction_breach",
                    "code": "receipt_contains_raw_canary",
                    **_audience_shape(resolved),
                    "error": "redaction_breach: receipt contains "
                             "the raw canary; receipts must carry "
                             "hashes only — rotate the canary and "
                             "re-run"}
        canary = shaped
    blockers: list[str] = []
    secret_fields = _receipt_secret_scan(receipt)
    if secret_fields:
        blockers.append("receipt_contains_raw_secret_fields:"
                        + ",".join(sorted(secret_fields)[:8]))
    core = receipt.get("receipt_core")
    hash_ok = verify_canary_receipt(receipt)
    if not hash_ok:
        blockers.append("receipt_hash_mismatch")
    core = core if isinstance(core, dict) else {}
    kind = str(core.get("kind") or receipt.get("proof_kind") or "")
    verdict = str(core.get("verdict") or receipt.get("verdict") or "")
    if canary and core.get("canary_sha256") != hashlib.sha256(
            canary.encode()).hexdigest():
        blockers.append("canary_hash_mismatch")
    retrieved_at = core.get("retrieved_at")
    now = _now()
    fresh = False
    if not isinstance(retrieved_at, (int, float)) or \
            isinstance(retrieved_at, bool):
        blockers.append("retrieved_at_missing")
    elif retrieved_at > now + CLOCK_SKEW_S:
        blockers.append("receipt_from_future")
    elif now - retrieved_at > hours * 3600:
        blockers.append("receipt_stale")
    else:
        fresh = True
    scopes = receipt.get("scopes")
    core_scopes = core.get("scopes") or {}
    criteria: dict[str, bool] = {}
    if not isinstance(scopes, dict) or not scopes:
        blockers.append("scope_rows_missing:"
                        "restricted_naming_unverifiable")
        scopes = {}
    owner = scopes.get("owner_dm") or {}
    criteria["owner_memory_searched"] = \
        "memory" in (owner.get("sources_searched") or [])
    criteria["owner_canary_present"] = \
        owner.get("canary_present") is True
    for scope in ("absent", "group"):
        row = scopes.get(scope) or {}
        criteria[f"{scope}_canary_absent"] = \
            row.get("canary_present") is False
        skipped = row.get("sources_skipped") or {}
        criteria[f"{scope}_memory_named_restricted"] = \
            "audience_restricted" in str(skipped.get("memory", ""))
    # Cross-check full rows against the hash-bound core so a forged
    # outer row cannot upgrade a fixture/rung_down core.
    for scope in ("absent", "group", "owner_dm"):
        crow = core_scopes.get(scope) or {}
        row = scopes.get(scope) or {}
        if crow and (crow.get("canary_present")
                     != row.get("canary_present")
                     or list(crow.get("sources_searched") or [])
                     != list(row.get("sources_searched") or [])):
            blockers.append(f"scope_row_core_mismatch:{scope}")
    criteria["hash_valid"] = hash_ok
    criteria["kind_live"] = kind == "live"
    criteria["verdict_pass"] = verdict == "pass"
    criteria["fresh"] = fresh
    criteria["no_raw_secret_fields"] = not secret_fields
    if kind == "fixture":
        level = "fixture"
        blockers.append("fixture_rung_never_live")
    elif kind == "rung_down":
        level = "rung_down"
        blockers.append("memory_rung_did_not_run")
    elif not hash_ok:
        level = "tampered"
    elif "receipt_stale" in blockers or \
            "receipt_from_future" in blockers:
        level = "stale"
    elif all(criteria.values()) and not blockers:
        level = "live"
    elif verdict == "fail" or kind == "live":
        level = "fail" if verdict == "fail" else "unverifiable"
    else:
        level = "unverifiable"
    return {"ok": True, "action": "canary_receipt_intake",
            **_audience_shape(resolved),
            "proof_level": level, "live": level == "live",
            "kind_claimed": kind or None,
            "verdict_claimed": verdict or None,
            "criteria": criteria, "blockers": sorted(set(blockers)),
            "canary_sha256": core.get("canary_sha256"),
            "receipt_sha256": receipt.get("receipt_sha256"),
            "retrieved_at": retrieved_at,
            "expiry_hours": hours,
            "next_steps": (
                ["Receipt verified live. Rotate/clean up the "
                 "seeded canary; re-proof needs a fresh canary."]
                if level == "live" else
                ["Not live: fix the named blockers, rotate to a "
                 "fresh canary, re-seed in the owner DM, re-run, "
                 "and intake the new receipt."]),
            "provenance": {"organ": "search_everything",
                           "retrieved_at": now}}


def search_everything(
    action: str = "status", query: str = "", text: str = "",
    sources: Any = "", types: Any = "", fusion: str = "",
    mode: str = "hybrid", limit: int = 10, offset: int = 0,
    since: str = "", before: str = "", parallel: bool = False,
    diversify: bool = False, deadline_s: int = 30,
    canary: str = "", step: str = "", receipt: Any = "",
    transport: str = "brain", bearer_present: bool = False,
    expiry_hours: int = 24, *, context: Any = None,
    audience: str | None = None,
    _search: Callable[..., dict[str, Any]] | None = None,
    _status: Callable[[], dict[str, Any]] | None = None,
    _sources: Callable[[], dict[str, Any]] | None = None,
    _retrieve: Callable[..., dict[str, Any]] | None = None,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    if not isinstance(action, str) or action.strip().lower() not in ACTIONS:
        return _bad(f"action must be one of {ACTIONS}, got {action!r}")
    action = action.strip().lower()
    resolved_audience = _resolve_audience(audience, context)
    if isinstance(resolved_audience, dict):
        return resolved_audience
    audience = resolved_audience
    if action == "ask":
        parsed = parse_ask(text or query)
        if parsed.get("ok") is False:
            return parsed
        action = parsed["action"]
        query = parsed.get("query", query)
        canary = parsed.get("canary", canary)
        if parsed.get("sources"):
            sources = parsed["sources"]
    if action == "canary":
        for _name, _value, _lo, _hi in (
                ("limit", limit, 1, MAX_LIMIT),
                ("offset", offset, 0, MAX_OFFSET),
                ("deadline_s", deadline_s, 1, 60)):
            _checked = _check_int(_name, _value, _lo, _hi)
            if isinstance(_checked, dict):
                return _checked
        return canary_proof(canary or query, context=context,
                            audience=audience,
                            deadline_s=deadline_s,
                            _search=_search, _now=_now)
    if action == "canary_runbook":
        return canary_runbook(
            step, context=context, audience=audience,
            transport=transport, bearer_present=bearer_present,
            expiry_hours=expiry_hours, _sources=_sources, _now=_now)
    if action == "canary_preflight":
        return canary_preflight(
            canary, context=context, audience=audience,
            transport=transport, bearer_present=bearer_present,
            expiry_hours=expiry_hours, _sources=_sources,
            _status=_status, _now=_now)
    if action == "canary_seed_plan":
        return canary_seed_plan(
            canary, context=context, audience=audience,
            expiry_hours=expiry_hours, _now=_now)
    if action == "canary_receipt_intake":
        return canary_receipt_intake(
            receipt, canary, context=context, audience=audience,
            expiry_hours=expiry_hours, _now=_now)
    if action == "status":
        try:
            out = (_status or _default_status(context))()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error_kind": "rung_failed",
                    **_audience_shape(audience),
                    "error": f"search status rung failed: {exc}"}
        return {"ok": True, "action": "status", "status": out,
                **_audience_shape(audience),
                "provenance": {"organ": "search_everything",
                               "retrieved_at": _now(),
                               "network": "none claimed"}}
    if action == "sources":
        try:
            out = (_sources or _default_sources())()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error_kind": "rung_failed",
                    **_audience_shape(audience),
                    "error": f"source vocabulary rung failed: {exc}"}
        return {"ok": True, "action": "sources", **out,
                **_audience_shape(audience),
                "private_sources": sorted(PRIVATE_SOURCES),
                "fusions": list(FUSIONS), "modes": list(MODES),
                "caps": {"limit": MAX_LIMIT, "offset": MAX_OFFSET,
                         "query_chars": MAX_QUERY}}
    # search / retrieve share validation
    if not isinstance(query, str) or not query.strip():
        return _bad("query must be a non-empty string")
    query = query.strip()
    if len(query) > MAX_QUERY:
        return _bad(f"query must be <= {MAX_QUERY} chars")
    limit = _check_int("limit", limit, 1, MAX_LIMIT)
    if isinstance(limit, dict):
        return limit
    offset = _check_int("offset", offset, 0, MAX_OFFSET)
    if isinstance(offset, dict):
        return offset
    for name, value in (("parallel", parallel), ("diversify", diversify)):
        if not isinstance(value, bool):
            return _bad(f"{name} must be a boolean")
    fetch = limit + offset
    retrieved_at = _now()
    if action == "retrieve":
        if audience == "restricted":
            return {"ok": False,
                    "error_kind": "audience_restricted",
                    "code": "audience_restricted",
                    **_audience_shape(audience),
                    "error": "audience_restricted: retrieve over "
                             "books/wisdom is private-corpus only"}
        if mode not in MODES:
            return _bad(f"mode must be one of {MODES}, got {mode!r}")
        try:
            out = (_retrieve or _default_retrieve(context))(
                query, top=fetch, mode=mode, diversify=diversify)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error_kind": "rung_failed",
                    "error": f"retrieve rung failed: {exc}"}
        hits = list(out.get("hits") or [])
        return {"ok": True, "action": "retrieve", "query": query,
                **_audience_shape(audience),
                "mode": mode, "total": len(hits),
                "limit": limit, "offset": offset,
                "hits": _page(hits, limit=limit, offset=offset,
                              fusion=mode, retrieved_at=retrieved_at),
                "sources_searched": out.get("sources_searched", []),
                "sources_skipped": out.get("sources_skipped", {}),
                "notes": out.get("notes", [])}
    # search
    src = _names(sources, "sources")
    if isinstance(src, dict):
        return src
    typ = _names(types, "types")
    if isinstance(typ, dict):
        return typ
    if fusion and fusion not in FUSIONS:
        return _bad(f"fusion must be one of {FUSIONS} or empty")
    deadline_s = _check_int("deadline_s", deadline_s, 1, 60)
    if isinstance(deadline_s, dict):
        return deadline_s
    for name, value in (("since", since), ("before", before)):
        if not isinstance(value, str) or len(value) > 64:
            return _bad(f"{name} must be a short date string")
    audience_skipped: dict[str, str] = {}
    if audience == "restricted" and src:
        kept = []
        for name in src:
            if name in PRIVATE_SOURCES:
                audience_skipped[name] = (
                    "audience_restricted: private source not "
                    "reachable from this audience")
            else:
                kept.append(name)
        src = kept
        if not src:
            return {"ok": True, "action": "search", "query": query,
                    **_audience_shape(audience),
                    "fusion": fusion or "configured-default",
                    "total": 0, "deduped": 0,
                    "limit": limit, "offset": offset, "hits": [],
                    "sources_searched": [],
                    "sources_skipped": audience_skipped,
                    "timings": {}, "elapsed": 0,
                    "notes": ["zero hits: every requested source "
                              "was audience_restricted"]}
    try:
        out = (_search or _default_search(context))(
            query=query, sources=src or None, limit=fetch,
            types=typ or None, since=since or None,
            before=before or None, fusion=fusion or None,
            parallel=parallel, deadline_s=float(deadline_s),
            audience=audience)
    except Exception as exc:  # noqa: BLE001 - unknown source/type/date
        return {"ok": False, "error_kind": "bad_input",
                "error": f"federated search refused: {exc}"}
    hits = list(out.get("hits") or [])
    notes: list[str] = []
    if audience == "restricted":
        # Belt to the pre-filter braces: a rung that returns a
        # private hit anyway never reaches the caller.
        kept_hits = [h for h in hits
                     if h.get("source") not in PRIVATE_SOURCES]
        dropped = len(hits) - len(kept_hits)
        if dropped:
            notes.append(
                f"audience filter dropped {dropped} private-source "
                "hit(s) returned by a rung")
            for h in hits:
                if h.get("source") in PRIVATE_SOURCES:
                    audience_skipped.setdefault(
                        str(h.get("source")),
                        "audience_restricted: private source not "
                        "reachable from this audience")
        hits = kept_hits
    if not hits:
        notes.append("zero hits: sources_searched/skipped name "
                     "exactly what ran and what did not")
    skipped = dict(out.get("sources_skipped", {}))
    skipped.update(audience_skipped)
    used_fusion = fusion or "configured-default"
    return {"ok": True, "action": "search", "query": query,
            **_audience_shape(audience),
            "fusion": used_fusion, "total": len(hits),
            "deduped": out.get("deduped", 0),
            "limit": limit, "offset": offset,
            "hits": _page(hits, limit=limit, offset=offset,
                          fusion=used_fusion,
                          retrieved_at=retrieved_at),
            "sources_searched": out.get("sources_searched", []),
            "sources_skipped": skipped,
            "timings": out.get("timings", {}),
            "elapsed": out.get("elapsed"),
            "notes": notes}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    # Never capture registry.context here: the registry stamps a
    # per-turn copy carrying loop_ctx/context_scope, so the tool
    # reads registry.context fresh on every call below.

    @registry.register(
        "search_everything",
        description=(
            "Federated search Devon surface: one query across "
            "memory, wisdom, books, docs, code, timeline, web and "
            "OSINT, fused legacy|rrf, paged, provenance on every "
            "hit, searched/skipped sources named. Plain words: "
            "'search everything for tide charts in memory, books', "
            "'which search sources are configured'. Actions: "
            "status|sources|search|retrieve|ask|canary|"
            "canary_runbook|canary_preflight|canary_seed_plan|"
            "canary_receipt_intake. Restricted "
            "audiences (any room but the owner DM) get public "
            "sources only; private sources are named skipped "
            "audience_restricted and retrieve is refused."),
        # Max reachable is private stores (memory/docs/code/
        # timeline/books/wisdom): NET_OUT alone was a capability
        # lie — data_collection/execution hold NET_OUT, no
        # MEM_READ, and must never reach the memory leg.
        capability=Capability.MEM_READ,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "search": Capability.MEM_READ,
            "retrieve": Capability.MEM_READ,
            "ask": Capability.MEM_READ,
            "canary": Capability.MEM_READ,
            "canary_runbook": Capability.MEM_READ,
            "canary_preflight": Capability.MEM_READ,
            "canary_seed_plan": Capability.MEM_READ,
            "canary_receipt_intake": Capability.MEM_READ,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "search.sources"],
            "outputs": ["search.hits", "search.status"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|search|retrieve|ask|"
                      "canary|canary_runbook|canary_preflight|"
                      "canary_seed_plan|canary_receipt_intake",
            "query": "str — search query (<=500 chars)",
            "text": "str — plain words for ask",
            "sources": "str — comma list to narrow, empty = fan-out",
            "types": "str — comma list of result types",
            "fusion": "str — legacy|rrf, empty = configured",
            "mode": "str — retrieve hybrid|keyword|semantic",
            "limit": "int — page size 1..50",
            "offset": "int — page offset 0..150",
            "since": "str — date floor", "before": "str — date ceiling",
            "parallel": "bool — parallel source fan-out",
            "diversify": "bool — retrieve MMR diversify",
            "deadline_s": "int — overall budget 1..60",
            "canary": "str — seeded DM canary token (>=16 "
                      "high-entropy chars) for canary proof "
                      "(private audience only, never echoed)",
            "step": "str — runbook step: preflight|seed|run|"
                    "capture|verify|rotate_cleanup",
            "receipt": "str — captured canary receipt JSON for "
                       "canary_receipt_intake (hashes only)",
            "transport": "str — brain|http (preflight bearer "
                         "check applies to http)",
            "bearer_present": "bool — bearer matched (server-set "
                              "over HTTP, never caller-claimed)",
            "expiry_hours": "int — proof window 1..720",
        },
        examples=["search everything for tide charts",
                  "which search sources are configured",
                  "search everything for Anu in memory, books",
                  "prove dm canary <seeded-token>",
                  "canary runbook", "canary preflight",
                  "canary seed plan"],
    )
    def search_everything_tool(
            action: str = "status", query: str = "", text: str = "",
            sources: str = "", types: str = "", fusion: str = "",
            mode: str = "hybrid", limit: int = 10, offset: int = 0,
            since: str = "", before: str = "", parallel: bool = False,
            diversify: bool = False, deadline_s: int = 30,
            canary: str = "", step: str = "", receipt: str = "",
            transport: str = "brain",
            bearer_present: bool = False,
            expiry_hours: int = 24) -> dict[str, Any]:
        return search_everything(
            action=action, query=query, text=text, sources=sources,
            types=types, fusion=fusion, mode=mode, limit=limit,
            offset=offset, since=since, before=before,
            parallel=parallel, diversify=diversify,
            deadline_s=deadline_s, canary=canary, step=step,
            receipt=receipt, transport=transport,
            bearer_present=bearer_present,
            expiry_hours=expiry_hours,
            context=getattr(registry, "context", None))
