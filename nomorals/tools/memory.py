"""Spine-native memory tools — first-class, granular, model-driven.

The old path exposed memory as one mega-tool (``memory`` with an action
enum) plus bolted-on prompt injection. These tools are granular so the
brain picks them naturally from plain language:

- ``memory_remember`` — decide what's worth keeping (she decides, not just
  what she's told)
- ``memory_recall`` — search memories
- ``memory_forget`` — GUARDED: only on explicit owner command
- ``memory_update`` — correct a record
- ``memory_consolidate`` — additive distillation (never deletes)
- ``memory_timeline`` — episodic walk through time
- ``memory_anticipate`` — surface what might matter soon
- ``memory_inspect`` — provenance + why a record ranks where it does
- ``memory_dashboard`` — memory health at a glance
- ``memory_correct`` — supersede a wrong record (audit trail kept)
- ``memory_tombstones`` / ``memory_restore`` — forgotten, restorable
- ``memory_weights`` / ``memory_tune_weights`` — recall weights + audit
- ``memory_rehearse`` / ``memory_maintain`` — upkeep ticks

The user's standing rule: never delete/forget except on explicit command.
Consolidation is additive — nothing is ever deleted by it.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)


def _manager(registry: Any):
    context = registry.context
    memory = getattr(context, "memory", None)
    if memory is None:
        raise RuntimeError("memory is off in this session")
    return memory


# ── audience enforcement (claim #16, layer 3) ────────────────────
# Belt to the capability braces: even if a caller widens the grant,
# memory tools enforce the turn's ``context_scope`` at execution.
# Absent scope = restricted (fail closed — internal/CLI callers
# must stamp a private scope explicitly). Restricted reads return
# own-room-origin records only (empty/other origin is unprovable
# and excluded, never default-allow); writes are refused named.

def _audience(registry: Any) -> dict[str, Any]:
    context = getattr(registry, "context", None)
    loop_ctx = getattr(context, "loop_ctx", None) or {}
    if not isinstance(loop_ctx, dict):
        loop_ctx = {}
    scope = loop_ctx.get("context_scope")
    if not isinstance(scope, dict):
        scope = {}
    own_keys = {str(k) for k in (
        scope.get("chat_key"), loop_ctx.get("chat_key")) if k}
    return {
        "restricted": not bool(scope.get("allow_cross_chat")),
        "own_keys": own_keys,
        "own_key": str(loop_ctx.get("chat_key")
                       or scope.get("chat_key") or ""),
    }


def _refused() -> dict[str, Any]:
    return {"ok": False, "code": "audience_restricted",
            "error": "audience_restricted: private memory is not "
                     "reachable from this audience"}


def _own_origin(record: Any, aud: dict[str, Any]) -> bool:
    origin = str(getattr(record, "origin", "") or "").strip()
    return origin in {f"chat:{k}" for k in aud["own_keys"]}


def _filter_records(records: list, aud: dict[str, Any],
                    limit: int) -> list:
    if not aud["restricted"]:
        return records[:limit] if limit else records
    own = [r for r in records if _own_origin(r, aud)]
    return own[:limit] if limit else own


# Restricted post-filtering fetches deeper than the requested
# limit so foreign records crowding the top of recall cannot
# starve own-room hits. Fetching is bounded: if the cap is hit
# while own-room hits are still short of the limit, the result
# names the limit and possible truncation instead of silently
# returning a starved set as if it were complete.
_RESTRICTED_FETCH_CAP = 1000


def _restricted_shape() -> dict[str, Any]:
    # Successful restricted reads are own-room-only, never a
    # refusal: name that shape distinctly from the ok=False
    # ``audience_restricted`` refusal used for writes/other rooms.
    return {"restricted": True, "audience": "own_room_only",
            "code": "audience_restricted_own_room_only"}


def _recall_filtered(memory: Any, query: str, limit: int,
                     aud: dict[str, Any], **kw: Any):
    """Recall + audience filter, fetching deeper when restricted.

    Returns (records, meta). Unrestricted: one fetch at ``limit``.
    Restricted: fetch x10, x100, ... up to _RESTRICTED_FETCH_CAP
    until own-room hits fill ``limit`` or the manager returns
    fewer than asked (nothing deeper exists). Meta names the
    fetch limit used and whether truncation is possible.
    """
    n = int(limit or 5)
    if not aud["restricted"] or n <= 0:
        result = memory.recall(query, limit=n, **kw)
        return _filter_records(
            getattr(result, "records", []) or [], aud, n), {}
    fetch = min(n * 10, _RESTRICTED_FETCH_CAP)
    while True:
        result = memory.recall(query, limit=fetch, **kw)
        raw = getattr(result, "records", []) or []
        own = _filter_records(raw, aud, n)
        exhausted = len(raw) < fetch
        if len(own) >= n or exhausted or fetch >= _RESTRICTED_FETCH_CAP:
            meta = {**_restricted_shape(),
                    "restricted_fetch_limit": fetch,
                    "restricted_may_be_truncated": bool(
                        len(own) < n and not exhausted)}
            return own, meta
        fetch = min(fetch * 10, _RESTRICTED_FETCH_CAP)


def register(registry: Any) -> None:
    """Register granular memory tools on the spine."""
    from ..core.policy import Capability

    @registry.register(
        "memory_remember",
        description=(
            "Save something worth remembering. Use when the owner shares a "
            "fact, preference, decision, or event that should persist beyond "
            "this conversation — or when you judge something from the "
            "exchange is worth keeping. kind: fact|preference|episode|"
            "decision|skill. importance 0-1. scope optionally namespaces it, "
            "e.g. project:devon-arena."
        ),
        capability=Capability.MEM_WRITE,
        parameters={
            "text": "str — what to remember",
            "kind": "str (optional) — fact|preference|episode|decision|skill",
            "importance": "float (optional) — 0-1, default 0.7",
            "scope": "str (optional) — memory space namespace",
        },
    )
    def _remember(text: str, kind: str = "fact",
                  importance: float = 0.7, scope: str = "") -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        memory = _manager(registry)
        record_id = memory.remember(
            text, kind=kind or "fact",
            importance=max(0.0, min(1.0, float(importance or 0.7))),
            scope=scope or "",
            source="spine:memory_remember",
        )
        return {"ok": True, "record_id": record_id}

    @registry.register(
        "memory_recall",
        description=(
            "Search long-term memory for anything relevant — facts, "
            "preferences, past decisions, episodes. Use proactively when a "
            "conversation touches on something she might know from before. "
            "Returns matching records with ids, kinds, and scores."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "query": "str — what to search for",
            "limit": "int (optional) — max results, default 5",
            "kind": "str (optional) — filter by memory kind",
            "scope": "str (optional) — restrict to a memory space",
        },
    )
    def _recall(query: str, limit: int = 5, kind: str = "",
                scope: str = "") -> dict[str, Any]:
        aud = _audience(registry)
        memory = _manager(registry)
        records, meta = _recall_filtered(
            memory, query, int(limit or 5), aud,
            kind=kind or "", scope=scope or "")
        return {
            "ok": True, **meta,
            "matches": [
                {
                    "id": r.id,
                    "kind": getattr(r, "kind", ""),
                    "text": getattr(r, "content", ""),
                    "score": round(float(getattr(r, "score", 0.0) or 0.0), 3),
                    "trust": getattr(r, "trust", ""),
                    "source": getattr(r, "source", ""),
                    "created": getattr(r, "created_at", ""),
                }
                for r in records
            ],
        }

    @registry.register(
        "memory_forget",
        description=(
            "Delete a memory record by id. GUARDED: only use when the owner "
            "explicitly asks to forget or delete something — never on your "
            "own initiative, never as cleanup, never during consolidation. "
            "Pass confirmed=true only when the request is an explicit owner "
            "command."
        ),
        capability=Capability.MEM_WRITE,
        parameters={
            "record_id": "str — the record to delete",
            "confirmed": "bool — must be true; confirms explicit owner command",
        },
    )
    def _forget(record_id: str, confirmed: bool = False) -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        if not confirmed:
            return {
                "ok": False,
                "error": "forget requires confirmed=true — only on explicit "
                         "owner command, never on your own initiative",
            }
        memory = _manager(registry)
        try:
            removed = memory.forget(record_id, reason="explicit",
                                    actor="devon-tool")
        except TypeError:  # duck-typed managers with the old signature
            removed = memory.forget(record_id)
        return {"ok": True, "removed": removed,
                "restorable": bool(removed),
                "note": "tombstoned; memory_restore brings it back"}

    @registry.register(
        "memory_update",
        description=(
            "Correct or refine an existing memory record. Use when the owner "
            "says 'that's wrong' or new information supersedes a stored "
            "record. Additive correction — the old text is replaced, the "
            "record keeps its id and history."
        ),
        capability=Capability.MEM_WRITE,
        parameters={
            "record_id": "str — the record to correct",
            "text": "str — the corrected content",
        },
    )
    def _update(record_id: str, text: str) -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        memory = _manager(registry)
        record = memory.get(record_id) or memory.find_one(record_id)
        if record is None:
            return {"ok": False, "error": f"no memory with id {record_id}"}
        # Correction per memory.correction_mode: supersede (default,
        # audit trail) or in-place.
        result = memory.correct(record.id, text, actor="devon-tool")
        return {"ok": bool(result.get("ok")),
                "record_id": result.get("id", record.id),
                "superseded": result.get("superseded"),
                "mode": result.get("mode")}

    @registry.register(
        "memory_consolidate",
        description=(
            "Review recent episodic memories and distill them into durable "
            "semantic facts. ADDITIVE ONLY — consolidation never deletes "
            "anything. Run periodically or when memory feels cluttered. "
            "Returns what was distilled."
        ),
        capability=Capability.MEM_WRITE,
        parameters={},
    )
    def _consolidate() -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        memory = _manager(registry)
        consolidate_fn = getattr(memory, "consolidate_additive", None)
        if consolidate_fn is not None:
            result = consolidate_fn()
        else:
            result = memory.consolidate(forget=False)
        if isinstance(result, dict):
            return {"ok": True, **result}
        return {"ok": True, "result": str(result)}

    @registry.register(
        "memory_timeline",
        description=(
            "Walk through episodic memories in time order around a query — "
            "what happened, when, in sequence. Use for 'what did we do last "
            "week' or reconstructing how something unfolded."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "query": "str — what to build a timeline around",
            "limit": "int (optional) — max episodes, default 10",
        },
    )
    def _timeline(query: str, limit: int = 10) -> dict[str, Any]:
        aud = _audience(registry)
        memory = _manager(registry)
        records, meta = _recall_filtered(
            memory, query, int(limit or 10), aud, kind="episode")
        episodes = sorted(
            records, key=lambda r: getattr(r, "created_at", "") or "")
        return {
            "ok": True, **meta,
            "episodes": [
                {
                    "id": r.id,
                    "text": getattr(r, "content", ""),
                    "created": getattr(r, "created_at", ""),
                }
                for r in episodes
            ],
        }

    @registry.register(
        "memory_anticipate",
        description=(
            "Proactive recall: given what's happening now, surface memories "
            "that might matter soon — upcoming commitments, related past "
            "decisions, people involved. Use when planning or when the "
            "conversation hints at future needs."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "query": "str — the current situation or plan",
            "limit": "int (optional) — max results, default 5",
        },
    )
    def _anticipate(query: str, limit: int = 5) -> dict[str, Any]:
        aud = _audience(registry)
        memory = _manager(registry)
        records, meta = _recall_filtered(
            memory, query, int(limit or 5), aud)
        # Prefer commitments, decisions, and preferences for anticipation.
        ranked = sorted(
            records,
            key=lambda r: (
                getattr(r, "kind", "") in ("decision", "preference", "commitment"),
                float(getattr(r, "score", 0.0) or 0.0),
            ),
            reverse=True,
        )
        return {
            "ok": True, **meta,
            "relevant": [
                {
                    "id": r.id,
                    "kind": getattr(r, "kind", ""),
                    "text": getattr(r, "content", ""),
                }
                for r in ranked
            ],
        }

    @registry.register(
        "memory_inspect",
        description=(
            "Inspect one memory like a body part: where it came from "
            "(source, origin, trust and why), its scope, supersession "
            "chain links, and — with a query — why it ranks where it "
            "does. Use when asked 'where did you learn that?' or before "
            "correcting/forgetting a record."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "record_id": "str — the record to inspect",
            "query": "str (optional) — explain ranking for this query",
        },
    )
    def _inspect(record_id: str, query: str = "") -> dict[str, Any]:
        aud = _audience(registry)
        memory = _manager(registry)
        record = memory.get(record_id) or memory.find_one(record_id)
        if aud["restricted"] and (
                record is None or not _own_origin(record, aud)):
            return _refused()
        rid = record.id if record is not None else record_id
        return {"ok": True, **memory.explain(rid, query or "")}

    @registry.register(
        "memory_dashboard",
        description=(
            "Memory-system health at a glance: record/trust/scope "
            "counts, index parity, recall weights + audit size, "
            "tombstones, consolidation/maintenance cadence, degraded "
            "recalls. Use to check your own memory before upkeep."
        ),
        capability=Capability.MEM_READ,
        parameters={},
    )
    def _dashboard() -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        return {"ok": True, **_manager(registry).dashboard()}

    @registry.register(
        "memory_correct",
        description=(
            "Correct a wrong memory. Supersedes it by default (old "
            "record kept as audit trail, excluded from recall); "
            "memory.correction_mode can make it in-place."
        ),
        capability=Capability.MEM_WRITE,
        parameters={
            "record_id": "str — the record to correct",
            "text": "str — the corrected content",
        },
    )
    def _correct(record_id: str, text: str) -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        memory = _manager(registry)
        record = memory.get(record_id) or memory.find_one(record_id)
        if record is None:
            return {"ok": False, "error": f"no memory with id {record_id}"}
        return memory.correct(record.id, text, actor="devon-tool")

    @registry.register(
        "memory_tombstones",
        description=(
            "List forgotten memories (tombstones) — what was deleted, "
            "when, why, by whom, and whether it can be restored."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "limit": "int (optional) — max entries, 0 = all",
        },
    )
    def _tombstones(limit: int = 0) -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        memory = _manager(registry)
        return {"ok": True,
                "tombstones": memory.tombstones(limit=int(limit or 0))}

    @registry.register(
        "memory_restore",
        description=(
            "Restore a forgotten memory from its tombstone/archive/"
            "quarantine, with its original id."
        ),
        capability=Capability.MEM_WRITE,
        parameters={"record_id": "str — the forgotten record to restore"},
    )
    def _restore(record_id: str) -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        return _manager(registry).restore(record_id, actor="devon-tool")

    @registry.register(
        "memory_weights",
        description=(
            "Current recall weights (recency/importance/semantic/"
            "lexical), the tuning mode, and the audit history of every "
            "tune."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "limit": "int (optional) — audit entries, 0 = all",
        },
    )
    def _weights(limit: int = 0) -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        memory = _manager(registry)
        return {"ok": True, "weights": dict(memory.weights),
                "history": memory.weight_history(limit=int(limit or 0))}

    @registry.register(
        "memory_tune_weights",
        description=(
            "Tune recall weights. Bounded by memory.weight_mode "
            "(floor/ceiling/step) and audited; non-finite values are "
            "rejected, never applied."
        ),
        capability=Capability.MEM_WRITE,
        parameters={
            "recency": "float (optional)",
            "importance": "float (optional)",
            "semantic": "float (optional)",
            "lexical": "float (optional)",
            "reason": "str (optional) — why, for the audit",
        },
    )
    def _tune_weights(recency: float = -1, importance: float = -1,
                      semantic: float = -1, lexical: float = -1,
                      reason: str = "") -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        updates = {k: v for k, v in (
            ("recency", recency), ("importance", importance),
            ("semantic", semantic), ("lexical", lexical))
            if v is not None and float(v) >= 0}
        return _manager(registry).tune_weights_detail(
            updates, actor="devon-tool", reason=reason or "tool")

    @registry.register(
        "memory_rehearse",
        description=(
            "Spaced rehearsal: boost fading durable memories (facts, "
            "preferences, skills) so they stay recallable."
        ),
        capability=Capability.MEM_WRITE,
        parameters={},
    )
    def _rehearse() -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        return _manager(registry).rehearse()

    @registry.register(
        "memory_maintain",
        description=(
            "Run memory maintenance now: health + index auto-repair + "
            "rehearsal + tombstone upkeep. Never deletes records."
        ),
        capability=Capability.MEM_WRITE,
        parameters={},
    )
    def _maintain() -> dict[str, Any]:
        if _audience(registry)["restricted"]:
            return _refused()
        from ..memory.cadence import maintenance_now
        return maintenance_now(_manager(registry))

    @registry.register(
        "memory_search_conversations",
        description=(
            "Search EVERY remembered conversation across all chats and "
            "surfaces (bot DM, userbot, WhatsApp, groups, channels) by "
            "words, person, chat, platform, kind or time. Total recall."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "query": "str — words to find",
            "limit": "int (optional) — 0 = unlimited",
            "chat_key": "str (optional) — only this chat",
            "person": "str (optional) — sender name/id",
            "platform": "str (optional)",
            "kind": "str (optional) — dm|group|channel",
        },
    )
    def _search_conversations(query: str, limit: int = 20,
                              chat_key: str = "", person: str = "",
                              platform: str = "",
                              kind: str = "") -> dict[str, Any]:
        aud = _audience(registry)
        if aud["restricted"]:
            # Model-supplied widening is ignored: own room only.
            if not aud["own_key"]:
                return {"ok": True, **_restricted_shape(),
                        "query": query, "messages": [], "count": 0}
            result = _manager(registry).search_conversations(
                query, limit=int(limit), chat_key=aud["own_key"],
                person="", platform="", kind="")
            messages = [m for m in result.get("messages", [])
                        if str(m.get("conversation_id") or "")
                        in aud["own_keys"]]
            return {"ok": True, **result, **_restricted_shape(),
                    "messages": messages, "count": len(messages)}
        return {"ok": True, **_manager(registry).search_conversations(
            query, limit=int(limit), chat_key=chat_key, person=person,
            platform=platform, kind=kind)}

    @registry.register(
        "memory_unified_recall",
        description=(
            "Unified recall: memories + conversations from every chat "
            "merged. Use naturally in any chat; provenance is in the "
            "result when asked, not narrated by default."
        ),
        capability=Capability.MEM_READ,
        parameters={
            "query": "str — what to remember",
            "limit": "int (optional)",
            "current_chat": "str (optional) — chat key you're in",
            "person": "str (optional)",
        },
    )
    def _unified_recall(query: str, limit: int = 10,
                        current_chat: str = "",
                        person: str = "") -> dict[str, Any]:
        aud = _audience(registry)
        if aud["restricted"]:
            if not aud["own_key"]:
                return {"ok": True, **_restricted_shape(),
                        "query": query, "memories": [], "messages": [],
                        "context_lines": [], "cross_chat": False}
            result = _manager(registry).unified_recall(
                query, limit=int(limit),
                current_chat=aud["own_key"], person="")
            own_origins = {f"chat:{k}" for k in aud["own_keys"]}
            memories = [m for m in result.get("memories", [])
                        if str(m.get("origin") or "").strip()
                        in own_origins]
            messages = [m for m in result.get("messages", [])
                        if str(m.get("conversation_id") or "")
                        in aud["own_keys"]]
            # Rebuild lines from the filtered set only — the
            # manager's merged lines are cross-chat by design.
            lines = [f"You remember: {m.get('content', '')}"
                     for m in memories]
            lines += [f"{m.get('sender') or 'someone'} said: "
                      f"{m.get('content', '')}" for m in messages]
            cap = int(limit) if limit else len(lines)
            return {"ok": True, **result, **_restricted_shape(),
                    "memories": memories,
                    "messages": messages,
                    "context_lines": lines[:cap],
                    "cross_chat": False}
        return {"ok": True, **_manager(registry).unified_recall(
            query, limit=int(limit), current_chat=current_chat,
            person=person)}

    @registry.register(
        "memory_chat_context",
        description=(
            "One chat's context model: who talks there, topics, recent "
            "thread, sharing status. No chat_key = every remembered chat."
        ),
        capability=Capability.MEM_READ,
        parameters={"chat_key": "str (optional)"},
    )
    def _chat_context(chat_key: str = "") -> dict[str, Any]:
        aud = _audience(registry)
        if aud["restricted"] and chat_key not in aud["own_keys"]:
            # No-arg overview and other rooms are refused restricted.
            return _refused()
        memory = _manager(registry)
        if chat_key:
            return {"ok": True, **memory.chat_context(chat_key)}
        return {"ok": True, **memory.chats_overview()}
