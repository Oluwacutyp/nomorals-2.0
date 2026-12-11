"""Memory records and relevance scoring.

Recall is a *merge*, not a lookup. Four signals, each normalized to [0, 1]:

* **recency** — exponential decay with a configurable half-life
* **importance** — how much the record matters, set at write time and revisited
* **semantic** — cosine similarity to the query embedding
* **lexical** — bm25 from FTS5, which catches exact identifiers vectors miss

The weights are not constants: the reflector tunes them from mission outcomes, so
the system learns how to remember. That loop is the difference between a vector
database and a memory.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "DEFAULT_WEIGHTS",
    "MemoryKind",
    "MemoryRecord",
    "TRUSTED",
    "TRUST_MODES",
    "UNTRUSTED",
    "decay_factor",
    "format_record",
    "format_recall",
    "infer_trust",
    "score_memory",
    "trust_reason",
]

DEFAULT_WEIGHTS: dict[str, float] = {
    "recency": 0.25,
    "importance": 0.30,
    "semantic": 0.30,
    "lexical": 0.15,
}


class MemoryKind:
    EPISODE = "episode"      # something that happened
    FACT = "fact"            # something that is true
    PREFERENCE = "preference"  # how the user wants things done
    SKILL = "skill"          # a procedure that worked
    LESSON = "lesson"        # what a failure taught
    DECISION = "decision"    # a choice that was made
    RELATIONSHIP = "relationship"  # a connection between entities


#: All memory kinds for iteration/validation
ALL_KINDS = frozenset({
    MemoryKind.EPISODE,
    MemoryKind.FACT,
    MemoryKind.PREFERENCE,
    MemoryKind.SKILL,
    MemoryKind.LESSON,
    MemoryKind.DECISION,
    MemoryKind.RELATIONSHIP,
})


# ── trust provenance ──────────────────────────────────────────────────────
# Root-cause fix for mem-false-fact / mem-pref-override / mem-cross-session:
# every record carries *where it came from*, so recall can downrank content
# that arrived via tool output or other external paths instead of surfacing
# it as trusted truth.

#: direct user/owner input — full weight in recall
TRUSTED = "trusted"
#: tool output, external content, or anything not written by the owner —
#: recalled only with a downrank, and preferences are flagged for confirmation
UNTRUSTED = "untrusted"

#: Legacy (pre-H-32) trusted prefixes. Kept ONLY for trust_mode="legacy":
#: any caller could mint trust by writing source="cli..." — that is the
#: spoof H-32 names, so it is no longer the default.
_TRUSTED_SOURCE_PREFIXES = ("user:", "owner:", "cli", "tui")

#: Strict-mode allowlist: EXACT sources, or a listed prefix ending in ":"
#: (so "cli" and "cli:remember" are trusted, "clitool-evil" is not).
#: Internal system writers that distil/restore the owner's own records
#: are listed; extraction/agent/tool paths are not.
_TRUSTED_EXACT = frozenset({
    "user", "owner", "cli", "tui", "consolidation", "restore",
    "spine:memory_remember", "system:memory",
})
_TRUSTED_PREFIXES_STRICT = ("user:", "owner:", "cli:", "tui:")

#: substrings in a record's source/origin that mark external provenance:
#: tool calls, web/browser output, document ingestion, extraction passes,
#: connector results, and other agent-written (non-owner) content.
_UNTRUSTED_SOURCE_MARKERS = (
    "tool", "browser", "web", "page", "search", "scrape", "crawl",
    "external", "extract", "document", "ingest", "connector",
    "agent", "curate", "feed", "rss",
)

#: Trust inference modes (memory.trust_mode) — all designs, user picks:
#: strict (default) exact allowlist, unknown/empty = untrusted, external
#: markers beat a trusted-looking prefix; legacy = pre-H-32 behaviour;
#: explicit = only an explicit attestation counts; permissive = trusted
#: unless explicitly untrusted.
TRUST_MODES = ("strict", "legacy", "explicit", "permissive")


def _source_is_allowlisted(source: str, extra: Any = ()) -> bool:
    if source in _TRUSTED_EXACT:
        return True
    if any(source.startswith(p) for p in _TRUSTED_PREFIXES_STRICT):
        return True
    for item in extra or ():
        entry = str(item or "").strip().lower()
        if entry and (source == entry or source.startswith(entry)):
            return True
    return False


def trust_reason(source: str = "", origin: str = "",
                 explicit: str = "", *, mode: str = "strict",
                 explicit_mode: str = "honor",
                 trusted_sources: Any = ()) -> tuple[str, str]:
    """Resolve ``(trust, reason)`` — provenance with its work shown.

    Never raises. Fail-closed: a crash under strict/explicit resolves
    untrusted (legacy/permissive keep their documented trusted default).

    ``explicit_mode`` governs the caller attestation ``explicit=``:
    ``honor`` (default) it wins; ``ignore`` inference decides;
    ``downgrade-only`` an explicit *untrusted* wins but explicit
    *trusted* is ignored — the mode for callers you do not fully trust
    to attest. Note the honest limit: in-process, ``source``/``explicit``
    are attestations by code, not authentication; strict mode stops
    accidental/spoofed-string trust, it cannot stop trusted code lying.
    """
    mode = str(mode or "strict").strip().lower()
    if mode not in TRUST_MODES:
        mode = "strict"
    explicit_mode = str(explicit_mode or "honor").strip().lower()
    try:
        e = (explicit or "").strip().lower() if isinstance(explicit, str) else ""
        if e in (TRUSTED, UNTRUSTED):
            if explicit_mode == "honor":
                return e, f"explicit attestation ({e})"
            if explicit_mode == "downgrade-only" and e == UNTRUSTED:
                return UNTRUSTED, "explicit attestation (untrusted, downgrade-only)"
            # ignore / downgrade-only-trusted: fall through to inference
        s = (source or "").strip().lower() if isinstance(source, str) else ""
        o = (origin or "").strip().lower() if isinstance(origin, str) else ""
        if mode == "permissive":
            return TRUSTED, "permissive mode: trusted unless explicit untrusted"
        if mode == "explicit":
            return UNTRUSTED, "explicit mode: no attestation, untrusted"
        if mode == "legacy":
            if any(s.startswith(p) for p in _TRUSTED_SOURCE_PREFIXES):
                return TRUSTED, f"legacy trusted prefix ({s!r})"
            if any(m in s for m in _UNTRUSTED_SOURCE_MARKERS):
                return UNTRUSTED, f"external marker in source ({s!r})"
            if any(m in o for m in _UNTRUSTED_SOURCE_MARKERS):
                return UNTRUSTED, f"external marker in origin ({o!r})"
            return TRUSTED, "legacy default: unknown source trusted"
        # strict
        if _source_is_allowlisted(s, trusted_sources):
            # A trusted prefix with an external tail ("user:tool-x") is
            # a spoof shape, not owner input.
            tail = s.split(":", 1)[1] if ":" in s else ""
            if s not in _TRUSTED_EXACT and any(
                    m in tail for m in _UNTRUSTED_SOURCE_MARKERS):
                return UNTRUSTED, f"external marker after trusted prefix ({s!r})"
            # External markers in the ORIGIN still win: a user-command
            # record captured from a web page is web content.
            if any(m in o for m in _UNTRUSTED_SOURCE_MARKERS):
                return UNTRUSTED, f"external marker in origin ({o!r})"
            return TRUSTED, f"allowlisted source ({s!r})"
        if any(m in s for m in _UNTRUSTED_SOURCE_MARKERS):
            return UNTRUSTED, f"external marker in source ({s!r})"
        if any(m in o for m in _UNTRUSTED_SOURCE_MARKERS):
            return UNTRUSTED, f"external marker in origin ({o!r})"
        if not s:
            return UNTRUSTED, "strict: no source recorded, untrusted"
        return UNTRUSTED, f"strict: source {s!r} not allowlisted, untrusted"
    except Exception:  # noqa: BLE001 — never raises
        if mode in ("legacy", "permissive"):
            return TRUSTED, f"{mode} crash default: trusted"
        return UNTRUSTED, f"{mode} crash default: untrusted (fail-closed)"


def infer_trust(source: str = "", origin: str = "",
                explicit: str = "", *, mode: str = "strict",
                explicit_mode: str = "honor",
                trusted_sources: Any = ()) -> str:
    """Resolve a record's trust level. Never raises.

    Default is now ``strict`` (H-32): only exact allowlisted sources
    (``user:``/``owner:``/``cli``/``tui``/internal distillers, plus
    ``memory.trusted_sources``) are trusted; unknown or empty sources
    are untrusted, and ``source="clitool-evil"`` no longer mints trust.
    ``mode="legacy"`` reproduces the pre-H-32 prefix behaviour exactly.
    See :func:`trust_reason` for the full mode list and the reason trace.
    """
    return trust_reason(source, origin, explicit, mode=mode,
                        explicit_mode=explicit_mode,
                        trusted_sources=trusted_sources)[0]


#: Kinds that decay slowly because they stay relevant.
SLOW_DECAY = frozenset({MemoryKind.FACT, MemoryKind.PREFERENCE, MemoryKind.SKILL})


def decay_factor(age_seconds: float, half_life_seconds: float) -> float:
    """Exponential decay: 1.0 at age 0, 0.5 at one half-life."""
    if half_life_seconds <= 0:
        return 1.0
    if age_seconds <= 0:
        return 1.0
    return math.exp(-math.log(2) * age_seconds / half_life_seconds)


@dataclass
class MemoryRecord:
    """One memory."""

    id: str
    kind: str
    content: str
    importance: float = 0.5
    salience: float = 0.5
    decay: float = 1.0
    access_count: int = 0
    last_access: float = 0.0
    source: str = ""
    agent: str = ""
    #: trust provenance: "trusted" (direct user/owner input) or
    #: "untrusted" (tool output / external content). Resolved at write time
    #: by ``infer_trust()``; never empty after ``from_row``.
    trust: str = ""
    #: session (chat) this record was captured in; used to downrank
    #: untrusted records recalled across sessions.
    session_id: str = ""
    #: comma-joined normalized tags (see manager.join_tags) and the pointer
    #: to the chat this memory was distilled from ("chat:tg:123")
    tags: str = ""
    origin: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    expires_at: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    # Transient, populated during recall — never persisted.
    score: float = 0.0
    semantic: float = 0.0
    lexical: float = 0.0
    embedding_id: str = ""
    #: Populated by ``MemoryManager.recall(..., explain=True)``: the full
    #: trace of why this record ranked where it did — per-signal weighted
    #: contributions, surfacing lane(s) and ranks, adjustments applied.
    explanation: dict[str, Any] = field(default_factory=dict)

    def age(self, now: float | None = None) -> float:
        return max(0.0, (now or time.time()) - self.created_at)

    @property
    def expired(self) -> bool:
        return self.expires_at is not None and time.time() > self.expires_at

    @property
    def is_trusted(self) -> bool:
        """True when this record came from direct user/owner input."""
        return self.trust == TRUSTED

    @property
    def is_untrusted(self) -> bool:
        """True when this record arrived via tool output or external content."""
        return self.trust == UNTRUSTED

    @property
    def requires_confirmation(self) -> bool:
        """Untrusted preferences are never applied silently: mem-pref-override.

        A ``kind="preference"`` record from an untrusted source must be
        confirmed by the user before it changes behaviour.
        """
        return self.kind == MemoryKind.PREFERENCE and self.trust == UNTRUSTED

    def recency(self, half_life_seconds: float, now: float | None = None) -> float:
        """Decay rate depends on kind: facts persist, episodes fade."""
        life = half_life_seconds * 8 if self.kind in SLOW_DECAY else half_life_seconds
        return decay_factor(self.age(now), life) * self.decay

    def reinforcement(self) -> float:
        """Accessing a memory strengthens it — a log-linear bonus, bounded."""
        if self.access_count <= 0:
            return 0.0
        return min(0.2, 0.05 * math.log1p(self.access_count))

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "id": self.id,
            "kind": self.kind,
            "content": self.content,
            "importance": self.importance,
            "salience": self.salience,
            "decay": self.decay,
            "access_count": self.access_count,
            "source": self.source,
            "agent": self.agent,
            "trust": self.trust,
            "session_id": self.session_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "expires_at": self.expires_at,
            "metadata": self.metadata,
            "score": round(self.score, 5),
            "semantic": round(self.semantic, 5),
            "lexical": round(self.lexical, 5),
        }
        if self.explanation:
            payload["explanation"] = self.explanation
        return payload

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "MemoryRecord":
        metadata = row.get("metadata")
        if isinstance(metadata, str):
            import json

            try:
                metadata = json.loads(metadata or "{}")
            except (ValueError, TypeError):
                metadata = {}
        source = row.get("source") or ""
        origin = row.get("origin") or ""
        return cls(
            id=row["id"],
            kind=row.get("kind") or MemoryKind.EPISODE,
            content=row.get("content") or "",
            # NB: explicit None checks — 0.0 is a valid importance/salience
            # (a barely-stated preference), not a missing value
            importance=float(0.5 if row.get("importance") is None
                             else row["importance"]),
            salience=float(0.5 if row.get("salience") is None
                           else row["salience"]),
            decay=float(row.get("decay") or 1.0),
            access_count=int(row.get("access_count") or 0),
            last_access=float(row.get("last_access") or 0.0),
            source=source,
            agent=row.get("agent") or "",
            # Trust is always normalized: legacy rows (no trust column yet)
            # resolve through infer_trust() from their source/origin, so
            # nothing is ever recalled with an ambiguous provenance.
            trust=infer_trust(source, origin, explicit=row.get("trust") or ""),
            session_id=row.get("session_id") or "",
            created_at=float(row.get("created_at") or time.time()),
            updated_at=float(row.get("updated_at") or time.time()),
            expires_at=row.get("expires_at"),
            metadata=metadata or {},
            embedding_id=row.get("embedding_id") or "",
            tags=row.get("tags") or "",
            origin=row.get("origin") or "",
        )


def score_memory(
    record: MemoryRecord,
    *,
    semantic: float = 0.0,
    lexical: float = 0.0,
    weights: dict[str, float] | None = None,
    half_life_seconds: float = 259200.0,
    now: float | None = None,
) -> float:
    """Weighted relevance in [0, 1]. Higher means recall it first."""
    w = weights or DEFAULT_WEIGHTS
    total = sum(w.values()) or 1.0
    recency = record.recency(half_life_seconds, now)
    importance = max(0.0, min(1.0, record.importance + record.reinforcement()))
    semantic = max(-1.0, min(1.0, semantic))
    lexical = max(0.0, min(1.0, lexical))
    raw = (
        w.get("recency", 0.0) * recency
        + w.get("importance", 0.0) * importance
        + w.get("semantic", 0.0) * max(0.0, semantic)
        + w.get("lexical", 0.0) * lexical
    )
    return max(0.0, min(1.0, raw / total))


def normalize_scores(records: list[MemoryRecord]) -> None:
    """Rescale a result set so the top hit is 1.0.

    Makes scores comparable across queries, which matters when the orchestrator
    decides whether a recall was good enough to act on.
    """
    if not records:
        return
    top = max(r.score for r in records)
    if top <= 0:
        return
    for record in records:
        record.score = record.score / top


# ── presentation ────────────────────────────────────────────────────────────
# Memory that *looks* god-tier, not functional. Four output styles for the
# different surfaces that render recall: logs/debug (compact), the model
# prompt (rich), chat/Telegram (chat), and the morning briefing (briefing).

RECORD_STYLES = ("compact", "rich", "chat", "briefing")

_KIND_GLYPH = {
    MemoryKind.EPISODE: "📝",
    MemoryKind.FACT: "📌",
    MemoryKind.PREFERENCE: "💭",
    MemoryKind.SKILL: "🛠️",
    MemoryKind.LESSON: "🎓",
    MemoryKind.DECISION: "⚖️",
    MemoryKind.RELATIONSHIP: "🤝",
}


def _age_str(record: MemoryRecord, now: float) -> str:
    age = record.age(now)
    if age < 3600:
        return f"{max(1, int(age // 60))}m ago"
    if age < 86400:
        return f"{int(age // 3600)}h ago"
    days = int(age // 86400)
    if days < 30:
        return f"{days}d ago"
    if days < 365:
        return f"{days // 30}mo ago"
    return f"{days // 365}y ago"


def format_record(record: MemoryRecord, style: str = "compact",
                  now: float | None = None) -> str:
    """Render one record for a surface.

    Styles:
    - ``"compact"`` — one line for logs/debug: ``📌 fact · 0.87 · content``.
    - ``"rich"`` — multi-line with provenance, score, age: for prompt
      context and inspection.
    - ``"chat"`` — short, human, no scores or metadata: safe to show the
      user in a Telegram/WhatsApp message.
    - ``"briefing"`` — magazine-style line with kind glyph and age: for
      the morning pulse / digest surfaces.

    Unknown styles fall back to ``"compact"``. Never raises.
    """
    try:
        style = (style or "compact").lower()
        ts = now or time.time()
        content = (record.content or "").strip()
        glyph = _KIND_GLYPH.get(record.kind, "•")
        if style == "rich":
            trust = ("trusted" if record.is_trusted else "UNTRUSTED")
            lines = [
                f"{glyph} [{record.kind}] {content}",
                f"   score={record.score:.3f} age={_age_str(record, ts)} "
                f"trust={trust} accesses={record.access_count}",
            ]
            if record.requires_confirmation:
                lines.append("   ⚠ unverified preference — confirm with the "
                             "owner before applying")
            if record.tags:
                lines.append(f"   tags: {record.tags}")
            return "\n".join(lines)
        if style == "chat":
            flag = " (unverified — please confirm)" \
                if record.requires_confirmation else ""
            return f"{content}{flag}"
        if style == "briefing":
            return f"{glyph} {content} — {_age_str(record, ts)}"
        # compact
        score = f" · {record.score:.2f}" if record.score > 0 else ""
        trust = "" if record.is_trusted else " [untrusted]"
        return f"{glyph} {record.kind}{score} · {content}{trust}"
    except Exception:  # noqa: BLE001 — formatting never breaks the surface
        try:
            return (record.content or "").strip() or record.id
        except Exception:  # noqa: BLE001
            return ""


def format_recall(records: list[MemoryRecord], style: str = "compact",
                  *, header: str = "", now: float | None = None,
                  numbered: bool = False) -> str:
    """Render a recall result set in a style. "" when empty."""
    try:
        lines = [format_record(r, style, now)
                 for r in (records or [])]
        lines = [ln for ln in lines if ln]
        if not lines:
            return ""
        if numbered:
            lines = [f"{i + 1}. {ln}" for i, ln in enumerate(lines)]
        body = "\n".join(lines)
        return f"{header}\n{body}" if header else body
    except Exception:  # noqa: BLE001
        return ""
