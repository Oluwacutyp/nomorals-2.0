"""Agent-drafts with the explicit-override rule (build-map #43).

The user's standing directive (2026-10-07), encoded exactly:

- DEFAULT: Devon drafts a post → asks "post directly or send for review?"
- OVERRIDE: the user explicitly says post ("post at 6 for engagement",
  "post this", "send it", "publish now", "reply now") → JUST POST IT.
  No re-confirmation. No hesitation. No reluctance. No policy text.
  Explicit instruction = execute.

The override is implemented by minting a real policy confirmation token
for the publish capability — the user's own words are the authorization,
and the policy layer records it in the audit log like any other
confirmation. This is not a bypass of the policy system; it IS the
policy system, fed by the owner's explicit intent.

Never posts without EITHER explicit owner intent OR review approval
(button tap / /approve). Drafts are SQLite-backed and owner-scoped.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..core.paths import nm_path

_log = get_logger(__name__)

__all__ = [
    "Draft",
    "DraftQueue",
    "detect_explicit_post",
    "draft_media_entries",
    "execute_post",
    "media_notes",
    "post_scheduled_draft",
    "schedule_post",
    "fire_draft_post",
    "DRAFT_POST_TOOL",
    "make_draft_post_fn",
    "wire_draft_poster",
    "propose_post",
    "parse_post_time",
    "EXPLICIT_POST_PATTERNS",
    "review_card",
    "render_review_batch",
    "add_variant",
    "review_buttons",
    "reviewable_drafts",
]

# ── statuses ────────────────────────────────────────────────────────────────

DRAFT = "draft"
PENDING_REVIEW = "pending_review"
APPROVED = "approved"
SCHEDULED = "scheduled"
POSTED = "posted"
DISCARDED = "discarded"

_VALID_TRANSITIONS = {
    DRAFT: {PENDING_REVIEW, DISCARDED},
    PENDING_REVIEW: {APPROVED, SCHEDULED, DISCARDED, DRAFT},
    APPROVED: {POSTED, SCHEDULED, DISCARDED},
    SCHEDULED: {POSTED, DISCARDED, PENDING_REVIEW},
    POSTED: set(),
    DISCARDED: set(),
}


@dataclass
class Draft:
    """One post draft moving through draft → review → posted."""

    id: str
    content: str
    platforms: list[str] = field(default_factory=list)
    scheduled_time: float | None = None
    status: str = DRAFT
    created_at: float = field(default_factory=time.time)
    posted_at: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


# ── explicit-post intent detection ────────────────────────────────────────────
# The standing directive: explicit "post", "submit", "apply now", "send it",
# or "reply now" means execute without reconfirming. These patterns detect the
# *posting* subset. Bare nouns ("read that post") must NOT match — every
# pattern requires a verb-like command form.

EXPLICIT_POST_PATTERNS: list[tuple[str, str]] = [
    # (regex, action) — action is "post" or "schedule"
    # A stated time wins over the bare verb, and it is checked FIRST:
    # "post it at 6" is a schedule for 6, not an order to post now.
    # Dropping the owner's stated time and posting immediately is the
    # one outcome this list must never produce.
    (r"\bpost\s+(?:(?:it|this|that)\s+)?at\s+(\d{1,2})"
     r"(?::(\d{2}))?\s*(am|pm)?\b", "schedule"),
    (r"\bpost\s+this\b", "post"),
    (r"\bpost\s+it\b", "post"),
    (r"\bpost\s+that\b", "post"),
    (r"\bpost\s+now\b", "post"),
    (r"\bpublish\s+now\b", "post"),
    (r"\bsend\s+it\b", "post"),
    (r"\breply\s+now\b", "post"),
    (r"\bsubmit\b", "post"),
    (r"\bschedule\s+(this|it|that)\b", "schedule"),
    (r"\bpost\s+it\s+for\s+engagement\b", "post"),
    (r"\bpost\s+for\s+engagement\b", "post"),
]

_AT_RE = re.compile(
    r"\bpost\s+(?:(?:it|this|that)\s+)?at\s+(\d{1,2})"
    r"(?::(\d{2}))?\s*(am|pm)?\b", re.IGNORECASE)


def parse_post_time(text: str, *, now: datetime | None = None) -> float | None:
    """Parse "post at 6" / "post at 6:30pm" → unix timestamp.

    Bare "at 6" means 6pm when 6pm is still ahead today, else 6am
    tomorrow. Explicit am/pm always wins. Returns None when no time found.
    """
    now = now or datetime.now()
    m = _AT_RE.search(text or "")
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = (m.group(3) or "").lower()
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    elif not ampm:
        # Bare hour: prefer the upcoming 6pm-style slot; if that's past,
        # fall to the morning slot tomorrow.
        evening = hour + 12 if hour < 12 else hour
        candidate = now.replace(hour=evening % 24, minute=minute,
                                second=0, microsecond=0)
        if candidate > now:
            return candidate.timestamp()
        morning = hour % 12
        candidate = (now + timedelta(days=1)).replace(
            hour=morning, minute=minute, second=0, microsecond=0)
        return candidate.timestamp()
    candidate = now.replace(hour=hour % 24, minute=minute,
                            second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate.timestamp()


def detect_explicit_post(text: str) -> dict[str, Any] | None:
    """Detect explicit-post intent in the owner's message.

    Returns ``{"action": "post"|"schedule", "at": ts|None}`` or None.
    Case-insensitive. The bare noun "post" ("read that post") never matches.

    The instruction must LEAD the message (dupfix3, 2026-11-12):
    an explicit-post instruction is a message that IS the
    instruction ("post this", "post this: <text>", "send it"),
    not a message that merely MENTIONS the phrase inside a
    question ("what should i post? ... then say 'post this'").
    A quoted/mentioned occurrence mid-message never fires it —
    the mention used to fire the override, whose canned reply
    contains the phrase, so every copy re-fired it.
    """
    text = (text or "").strip()
    if not text:
        return None
    for pattern, action in EXPLICIT_POST_PATTERNS:
        m = re.match(pattern, text, re.IGNORECASE)
        if not m:
            continue
        at = parse_post_time(text) if action == "schedule" else None
        return {"action": action, "at": at, "matched": m.group(0)}
    return None


# ── draft queue ─────────────────────────────────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS social_drafts (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    platforms TEXT NOT NULL DEFAULT '[]',
    scheduled_time REAL,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at REAL NOT NULL,
    posted_at REAL,
    metadata TEXT NOT NULL DEFAULT '{}'
)
"""


def _db_path(explicit: str | Path | None) -> Path:
    if explicit:
        return Path(explicit)
    # Slice 165: the old Path.home() default froze
    # ``~/.nomorals/social_drafts.db`` regardless of NM_HOME. The
    # seam reads NM_HOME at call time.
    return nm_path("social_drafts.db")


class DraftQueue:
    """Draft lifecycle over one table. Owner-scoped, never raises on read.

    Native path: a SQLite file (``social_drafts.db``). When a document
    store is resolved (Mongo program P5 — an explicit ``store`` or the
    boot ambient), the same lifecycle runs over the seam in the
    ``social-drafts__social_drafts`` collection (registered in
    storage.sidecars), with the file's existing drafts imported once
    at first construction. Transitions are single-row updates either
    way; the transition graph is identical on both paths.
    """

    def __init__(self, db_path: str | Path | None = None,
                 *, store: Any = None) -> None:
        self._path = _db_path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._db: sqlite3.Connection | None = None
        self._port: Any = None
        from ..storage.sidecars import sidecar_port

        port = sidecar_port("social-drafts", _SCHEMA, ("social_drafts",),
                            self._path, store=store)
        if port is not None:
            table = port.tables["social_drafts"]

            def write_drafts(rows: list[dict[str, Any]]) -> int:
                for row in rows:
                    table.put(row)
                return len(rows)

            port.ensure_imported({"social_drafts": write_drafts})
            self._port = port
            return
        self._db = sqlite3.connect(str(self._path))
        self._db.row_factory = sqlite3.Row
        self._db.execute(_SCHEMA)
        self._db.commit()

    @staticmethod
    def _to_draft(row: dict[str, Any]) -> Draft:
        import json as _json
        return Draft(
            id=row["id"], content=row["content"],
            platforms=_json.loads(row["platforms"] or "[]"),
            scheduled_time=row.get("scheduled_time"), status=row["status"],
            created_at=row["created_at"], posted_at=row.get("posted_at"),
            metadata=_json.loads(row["metadata"] or "{}"))

    # -- CRUD ---------------------------------------------------------------
    def create_draft(self, content: str,
                     platforms: list[str] | None = None,
                     *, metadata: dict[str, Any] | None = None) -> Draft:
        import json as _json
        from ..core.ids import new_id
        draft = Draft(id=new_id(), content=(content or "").strip(),
                      platforms=list(platforms or []),
                      metadata=dict(metadata or {}))
        if not draft.content:
            raise ValueError("draft content is empty")
        if self._port is not None:
            self._port.tables["social_drafts"].put({
                "id": draft.id, "content": draft.content,
                "platforms": _json.dumps(draft.platforms),
                "scheduled_time": None, "status": DRAFT,
                "created_at": draft.created_at, "posted_at": None,
                "metadata": _json.dumps(draft.metadata)})
            return draft
        self._db.execute(
            "INSERT INTO social_drafts (id, content, platforms, status,"
            " created_at, metadata) VALUES (?,?,?,?,?,?)",
            (draft.id, draft.content, _json.dumps(draft.platforms),
             DRAFT, draft.created_at, _json.dumps(draft.metadata)))
        self._db.commit()
        return draft

    def get(self, draft_id: str) -> Draft | None:
        import json as _json
        if self._port is not None:
            row = self._port.tables["social_drafts"].get(draft_id)
            return self._to_draft(row) if row is not None else None
        row = self._db.execute(
            "SELECT * FROM social_drafts WHERE id = ?",
            (draft_id,)).fetchone()
        if row is None:
            return None
        return Draft(
            id=row["id"], content=row["content"],
            platforms=_json.loads(row["platforms"] or "[]"),
            scheduled_time=row["scheduled_time"], status=row["status"],
            created_at=row["created_at"], posted_at=row["posted_at"],
            metadata=_json.loads(row["metadata"] or "{}"))

    def _transition(self, draft_id: str, to: str) -> Draft:
        draft = self.get(draft_id)
        if draft is None:
            raise KeyError(f"unknown draft {draft_id!r}")
        allowed = _VALID_TRANSITIONS.get(draft.status, set())
        if to not in allowed:
            raise ValueError(
                f"cannot move draft {draft_id!r} from {draft.status!r} to {to!r}")
        if self._port is not None:
            self._port.tables["social_drafts"].update(
                draft_id, {"status": to})
        else:
            self._db.execute(
                "UPDATE social_drafts SET status = ? WHERE id = ?",
                (to, draft_id))
            self._db.commit()
        draft.status = to
        return draft

    def propose(self, draft_id: str) -> Draft:
        """Draft → pending_review (Devon asks: post directly or review?)."""
        return self._transition(draft_id, PENDING_REVIEW)

    def approve(self, draft_id: str) -> Draft:
        """Review approved (button tap / /approve)."""
        return self._transition(draft_id, APPROVED)

    def discard(self, draft_id: str) -> Draft:
        return self._transition(draft_id, DISCARDED)

    def mark_posted(self, draft_id: str) -> Draft:
        draft = self.get(draft_id)
        if draft is None:
            raise KeyError(f"unknown draft {draft_id!r}")
        if self._port is not None:
            posted_at = time.time()
            self._port.tables["social_drafts"].update(
                draft_id, {"status": POSTED, "posted_at": posted_at})
            draft.status = POSTED
            draft.posted_at = posted_at
            return draft
        self._db.execute(
            "UPDATE social_drafts SET status = ?, posted_at = ? WHERE id = ?",
            (POSTED, time.time(), draft_id))
        self._db.commit()
        draft.status = POSTED
        draft.posted_at = time.time()
        return draft

    def schedule(self, draft_id: str, when_ts: float) -> Draft:
        draft = self._transition(draft_id, SCHEDULED)
        if self._port is not None:
            self._port.tables["social_drafts"].update(
                draft_id, {"scheduled_time": when_ts})
        else:
            self._db.execute(
                "UPDATE social_drafts SET scheduled_time = ? WHERE id = ?",
                (when_ts, draft_id))
            self._db.commit()
        draft.scheduled_time = when_ts
        return draft

    def update_content(self, draft_id: str, content: str) -> Draft:
        """Replace a draft's content — the Edit flow's write.

        Same dual-backend shape as :meth:`schedule`: the seam
        (``_port``) when this queue is seam-backed, native sqlite
        otherwise, so an edit lands on whichever store the queue
        actually runs on."""
        draft = self.get(draft_id)
        if draft is None:
            raise KeyError(f"unknown draft {draft_id!r}")
        content = (content or "").strip()
        if not content:
            raise ValueError("draft content is empty")
        if self._port is not None:
            self._port.tables["social_drafts"].update(
                draft_id, {"content": content})
        else:
            self._db.execute(
                "UPDATE social_drafts SET content = ? WHERE id = ?",
                (content, draft_id))
            self._db.commit()
        draft.content = content
        return draft

    def update_metadata(self, draft_id: str,
                        metadata: dict[str, Any]) -> Draft:
        """Replace a draft's metadata dict — same dual-backend
        shape as :meth:`update_content`."""
        import json as _json
        draft = self.get(draft_id)
        if draft is None:
            raise KeyError(f"unknown draft {draft_id!r}")
        if self._port is not None:
            self._port.tables["social_drafts"].update(
                draft_id, {"metadata": _json.dumps(metadata)})
        else:
            self._db.execute(
                "UPDATE social_drafts SET metadata = ? WHERE id = ?",
                (_json.dumps(metadata), draft_id))
            self._db.commit()
        draft.metadata = dict(metadata)
        return draft

    def pending(self) -> list[Draft]:
        if self._port is not None:
            rows = self._port.tables["social_drafts"].find(
                {"status": {"$in": [DRAFT, PENDING_REVIEW, APPROVED,
                                    SCHEDULED]}})
            rows.sort(key=lambda r: r["created_at"], reverse=True)
            return [self._to_draft(r) for r in rows]
        rows = self._db.execute(
            "SELECT * FROM social_drafts WHERE status IN ('draft',"
            " 'pending_review', 'approved', 'scheduled')"
            " ORDER BY created_at DESC").fetchall()
        return [self.get(r["id"]) for r in rows if self.get(r["id"])]

    def list_by_status(self, status: str, *, limit: int = 20) -> list[Draft]:
        """Drafts in one exact status, newest first.

        The read :meth:`pending` cannot give: terminal states
        (``posted``, ``discarded``) are invisible to it, and the
        repurpose surface (WS3-P7) sources its material from what
        already posted.  Same dual-backend shape as pending().
        """
        status = str(status or "")
        if self._port is not None:
            rows = self._port.tables["social_drafts"].find(
                {"status": status})
            rows.sort(key=lambda r: r["created_at"], reverse=True)
            return [self._to_draft(r) for r in rows[: int(limit)]]
        rows = self._db.execute(
            "SELECT * FROM social_drafts WHERE status = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (status, int(limit))).fetchall()
        return [self.get(r["id"]) for r in rows if self.get(r["id"])]

    def find_by_content(self, content: str, *,
                        platform: str = "") -> list[Draft]:
        """Drafts whose content matches ``content`` exactly,
        newest first, optionally narrowed to drafts queued for
        ``platform`` (a draft with no platform list matches any —
        it was queued for the default set). The read seam the
        measurement spine's outcome joins use (WS4 P5's claim
        feed; the briefs loop keeps its own store): publishing
        writes no draft id onto a post row, so exact content +
        platform identity is the only deterministic link. Never
        raises on read."""
        try:
            if self._port is not None:
                rows = self._port.tables["social_drafts"].find(
                    {"content": content})
                rows.sort(key=lambda r: r["created_at"], reverse=True)
                drafts = [self._to_draft(r) for r in rows]
            else:
                rows = self._db.execute(
                    "SELECT * FROM social_drafts WHERE content = ?"
                    " ORDER BY created_at DESC", (content,)).fetchall()
                drafts = [self.get(r["id"]) for r in rows
                          if self.get(r["id"])]
        except Exception:  # noqa: BLE001 - a read never raises
            return []
        if platform:
            drafts = [d for d in drafts
                      if not d.platforms or platform in d.platforms]
        return drafts

    def close(self) -> None:
        if self._db is None:
            return  # seam path: the store is shared, not organ-owned
        try:
            self._db.close()
        except Exception:  # noqa: BLE001
            pass


# ── review UI ─────────────────────────────────────────────────────────────────

def reviewable_drafts(queue: DraftQueue) -> list[Draft]:
    """Drafts awaiting a review decision, in the queue's pending order.

    The one definition every review surface shares — the batch digest,
    the /drafts board, the morning briefing, the weekly report — so a
    draft's number (#n) names the same draft on all of them. A draft
    still in ``draft`` was never proposed; ``pending_review`` is
    mid-question; ``scheduled`` was queued at a window by the weekly
    pipeline but never decided (the #43 rule: scheduling is not
    approval). ``approved`` is decided and ``posted``/``discarded``
    are terminal, so none of those are reviewable.
    """
    return [d for d in queue.pending()
            if d.status in (DRAFT, PENDING_REVIEW, SCHEDULED)]


def propose_post(draft: Draft) -> tuple[str, list[tuple[str, str]]]:
    """Build the review message: draft preview + the standing question.

    Returns (message_text, buttons) where buttons are (label, callback_data).
    Callback data is namespaced ``draft:<action>:<id>`` for the chat layer.
    """
    preview = draft.content[:280] + ("…" if len(draft.content) > 280 else "")
    platforms = ", ".join(draft.platforms) or "default platforms"
    text = (
        f"📝 Draft ready ({platforms}):\n\n{preview}\n\n"
        f"Post directly or send for review?"
    )
    buttons = [
        ("📮 Post now", f"draft:post:{draft.id}"),
        ("⏰ Schedule", f"draft:schedule:{draft.id}"),
        ("✏️ Edit", f"draft:edit:{draft.id}"),
        ("🗑 Discard", f"draft:discard:{draft.id}"),
    ]
    return text, buttons


# ── review presentation ─────────────────────────────────────────────────────
# God-tier review UX: styled cards with virality + hook type (not raw
# previews), a morning "N drafts need review" batch digest, and A/B hook
# variants stored in metadata (no schema change).


def review_buttons(draft: Draft) -> list[tuple[str, str]]:
    """The standing-question buttons for a draft. Callback data is
    namespaced ``draft:<action>:<id>`` for the chat layer."""
    return [
        ("📮 Post now", f"draft:post:{draft.id}"),
        ("⏰ Schedule", f"draft:schedule:{draft.id}"),
        ("🧪 Variants", f"draft:variants:{draft.id}"),
        ("✏️ Edit", f"draft:edit:{draft.id}"),
        ("🗑 Discard", f"draft:discard:{draft.id}"),
    ]


def review_card(draft: Draft, *, platform: str = "telegram") -> str:
    """A styled review card: preview + virality + hook type + pillar.

    This is what the owner actually reads in the morning — a plain
    preview buries the decision signal (is it strong? what's the hook?).
    Never raises.
    """
    try:
        from .chat.style import section, stat_line, quote
        from .voice import hook_type, virality_score

        preview = draft.content[:280] + ("…" if len(draft.content) > 280 else "")
        platforms = ", ".join(draft.platforms) or "default platforms"
        vs = virality_score(draft.content, platform=draft.platforms[0]
                            if draft.platforms else "x")
        hook = hook_type(draft.content)
        pillar = (draft.metadata or {}).get("pillar", "")
        variants = (draft.metadata or {}).get("variants", [])

        lines = [
            section("📝", f"draft review — {platforms}"),
            "",
            quote(preview),
            "",
            stat_line("Virality", f"{vs.score:.0f}/100", vs.grade),
            stat_line("Hook", hook.replace("_", " ")),
        ]
        if pillar:
            lines.append(stat_line("Pillar", str(pillar)))
        if variants:
            lines.append(stat_line("Variants", f"{len(variants)} A/B hooks"))
        if draft.scheduled_time:
            when = datetime.fromtimestamp(draft.scheduled_time).strftime("%a %H:%M")
            lines.append(stat_line("Scheduled", when))
        if vs.score < 40 and vs.reasons:
            lines += ["", f"⚠️ {vs.reasons[0]}"]
        lines += ["", "Post directly, or send it back for review?"]
        return "\n".join(lines)
    except Exception:  # noqa: BLE001
        return propose_post(draft)[0]


def _review_line(number: int, draft: Draft, *, platform: str = "telegram",
                 full: bool = False) -> str:
    """One review line: ``N. [score/100 · hook] text``.

    ``full`` carries the item's whole text (the /drafts board: the owner
    reads the full detail, never a 70-char cut); the digest default keeps
    the 70-char preview. A decided draft carries its mark on the line,
    so a board re-render after a tap shows the decision in place.
    Never raises.
    """
    try:
        from .voice import hook_type, virality_score

        try:
            vs = virality_score(draft.content, platform=draft.platforms[0]
                                if draft.platforms else "x")
            hook = hook_type(draft.content).replace("_", " ")
        except Exception:  # noqa: BLE001
            vs = None
            hook = "?"
        if full:
            text = draft.content.replace("\n", " ")
        else:
            text = draft.content[:70].replace("\n", " ")
            if len(draft.content) > 70:
                text += "…"
        score = f"{vs.score:.0f}" if vs else "?"
        line = f"{number}. [{score}/100 · {hook}] {text}"
    except Exception:  # noqa: BLE001
        line = f"{number}. {draft.content[:70]}"
    if draft.status in (APPROVED, POSTED):
        line += " — ✅ posted"
    elif draft.status == DISCARDED:
        line += " — 🗑️ discarded"
    return line


def render_review_batch(drafts: list[Draft], *, platform: str = "telegram",
                        full: bool = False) -> str:
    """The morning digest: "3 drafts need review" with one line each.

    Each line carries the decision signal — virality, hook, pillar — so
    the owner can approve the strong ones without opening every card.
    ``full`` renders each item's whole text (the /drafts board); the
    digest default keeps the 70-char preview. Never raises.
    """
    try:
        from .chat.style import section

        drafts = list(drafts or [])
        if not drafts:
            return "📝 no drafts waiting for review."
        lines = [section("📝", f"{len(drafts)} draft{'s' if len(drafts) != 1 else ''} need review"), ""]
        for i, d in enumerate(drafts, 1):
            lines.append(_review_line(i, d, platform=platform, full=full))
        lines += ["", "tap a draft to review it, or say \"post them all\"."]
        return "\n".join(lines)
    except Exception:  # noqa: BLE001
        return f"{len(drafts or [])} drafts need review."


def render_review_page(items: list[tuple[int, Draft]], *, page: int,
                       pages: int, total: int,
                       platform: str = "telegram") -> str:
    """One /drafts board page: the page's items at FULL detail, globally
    numbered, decided items marked.

    ``items`` is ``[(global_number, draft), ...]`` for this page;
    ``total`` is the board's whole count (the header names the page
    against it). The board owns its pager — the generic reader cannot
    carry per-page item actions — so a page is a short plain render,
    never a long-send. Never raises.
    """
    try:
        from .chat.style import section

        items = list(items or [])
        if not items:
            return "📝 no drafts waiting for review."
        lines = [section("📝", f"Drafts — page {page} of {pages} "
                       f"({total} to review)"), ""]
        for number, draft in items:
            lines.append(_review_line(number, draft, platform=platform,
                                      full=True))
        lines += ["",
                  f"page {page} of {pages} · open one: /drafts show <n>"]
        return "\n".join(lines)
    except Exception:  # noqa: BLE001
        return f"{total} drafts need review."


def add_variant(queue: DraftQueue, draft_id: str, hook_text: str) -> Draft:
    """Store an A/B hook variant on a draft (in metadata — no schema change).

    ``hook_text`` is an alternative FIRST LINE; the body stays the draft's.
    The review UI shows variants so the owner picks the strongest hook.

    The write goes through the queue's own backend
    (:meth:`DraftQueue.update_metadata`): a seam-backed queue has
    no ``_db`` at all, and writing through the native handle there
    used to raise AttributeError into a caller's bare swallow —
    variants silently never persisted on seam-backed queues.
    """
    draft = queue.get(draft_id)
    if draft is None:
        raise KeyError(f"unknown draft {draft_id!r}")
    hook_text = (hook_text or "").strip()
    if not hook_text:
        raise ValueError("variant hook text is empty")
    meta = dict(draft.metadata or {})
    variants = list(meta.get("variants") or [])
    if hook_text not in variants:
        variants.append(hook_text)
        meta["variants"] = variants
        queue.update_metadata(draft_id, meta)
        draft.metadata = meta
    return draft


# ── draft media ─────────────────────────────────────────────────────────────
#
# A draft's media lives in ``metadata["media"]`` — a list of entries
# written when the draft was created (the GS desk landing attaches
# its PNG this way): ``{"artifact": <id>, "mime": ..., "name": ...}``
# for artifact-store media, or ``{"path": ...}`` for a file on disk.
# The publish path below the manager already carries media (the
# post row records media_paths; adapters receive them); what was
# missing was THIS layer loading the draft's entries and handing
# resolved files down. Media here is load-bearing, exactly as it
# is in the publish path (a Postiz upload failure fails that post;
# a personal-surface send failure fails that result): an entry
# that no longer resolves fails the execution BEFORE anything
# posts — a text-only post must never masquerade as the full draft.


def draft_media_entries(draft: Draft) -> list[dict[str, Any]]:
    """The draft's media entries, in draft order. Bare-string
    entries are artifact refs (the earliest shape)."""
    raw = (draft.metadata or {}).get("media")
    if not isinstance(raw, list):
        return []
    entries: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            entries.append(item)
        elif isinstance(item, str) and item:
            entries.append({"artifact": item})
    return entries


def _media_store_for(manager: Any, explicit: Any) -> Any:
    """The artifact store draft media resolves against: an
    explicitly passed store, then the context's, then the canonical
    construction over the manager's db (the same ArtifactStore +
    BlobStore-beside-the-db shape the composition roots build)."""
    if explicit is not None:
        return explicit
    context_store = getattr(
        getattr(manager, "context", None), "artifact_store", None)
    if context_store is not None:
        return context_store
    db = getattr(manager, "db", None)
    if db is None:
        return None
    try:
        from ..storage.artifacts import ArtifactStore
        from ..storage.blob import BlobStore

        db_path = getattr(db, "path", None)
        blob_dir = (Path(db_path).parent / "blobs" if db_path
                    else Path("data/blobs"))
        return ArtifactStore(db, BlobStore(db, blob_dir))
    except Exception:  # noqa: BLE001 — no store is a resolution failure
        return None


def _resolve_media_entry(
    entry: dict[str, Any], store: Any
) -> tuple[bytes, str, str] | str:
    """One entry → (data, name, mime), or a problem string naming
    the media (by its display name — never an internal id)."""
    import mimetypes

    name = str(entry.get("name") or "")
    mime = str(entry.get("mime") or "")
    label = name or "a media item"
    art_ref = str(entry.get("artifact") or "")
    path = str(entry.get("path") or "")
    if art_ref:
        if store is None:
            return (f"{label} could not be loaded — no artifact "
                    "store is available to resolve it")
        art = None
        data = None
        try:
            art = store.resolve(art_ref)
            if art is not None:
                data = store.read(art.id)
        except Exception:  # noqa: BLE001 — a read failure is a miss
            art, data = None, None
        if art is None or data is None:
            return f"{label} is no longer in the artifact store"
        if not name:
            ext = mimetypes.guess_extension(mime or art.mime or "") or ""
            name = f"media{ext}"
        return data, name, (mime or art.mime or "")
    if path:
        file_path = Path(path)
        if not file_path.is_file():
            return (f"{label} is missing — the file it points to "
                    "is gone")
        try:
            data = file_path.read_bytes()
        except OSError as exc:
            return f"{label} could not be read: {exc}"
        return data, (name or file_path.name), (
            mime or mimetypes.guess_type(file_path.name)[0] or "")
    return f"{label} names no artifact and no file — nothing to post"


def _materialize_media(
    resolved: list[tuple[bytes, str, str]], directory: Path
) -> list[str]:
    """Write resolved media bytes into ``directory`` under their
    display names (deduped), returning the paths in draft order."""
    paths: list[str] = []
    used: set[str] = set()
    for index, (data, name, _mime) in enumerate(resolved):
        safe = Path(name or f"media-{index}").name or f"media-{index}"
        candidate = safe
        n = 1
        while candidate in used:
            n += 1
            stem, dot, ext = safe.rpartition(".")
            candidate = (f"{stem}-{n}{dot}{ext}" if dot
                         else f"{safe}-{n}")
        used.add(candidate)
        target = directory / candidate
        target.write_bytes(data)
        paths.append(str(target))
    return paths


def _media_failure_outcome(
    content: str, platforms: list[str] | None, draft: Draft | None,
    problem: str,
) -> Any:
    """The honest pre-post failure: one failed result per target
    platform, media error code, and NO publish — the draft keeps
    its state and nothing anywhere claims it posted."""
    from .base import ERROR_MEDIA, PostResult
    from .manager import PublishOutcome

    targets = list(platforms or (draft.platforms if draft else [])
                   or [])
    names = targets or ["draft"]
    return PublishOutcome(content=content, results=[
        PostResult(platform=name, ok=False, error=problem,
                   error_code=ERROR_MEDIA)
        for name in names])


def media_notes(outcome: Any) -> str:
    """One owner-facing summary of how a posted draft's media
    travelled, read from the per-platform records the publish
    itself wrote (offered vs carried in each result's metrics).
    "" when the draft carried no media or nothing posted — so
    media-less executions render exactly as they always have."""
    lines: list[str] = []
    carried_all: list[str] = []
    for result in getattr(outcome, "results", []) or []:
        if not getattr(result, "ok", False):
            continue
        metrics = getattr(result, "metrics", None) or {}
        offered = metrics.get("media_offered")
        if not offered:
            continue
        offered = int(offered)
        carried = int(metrics.get("media_carried", 0) or 0)
        if carried >= offered:
            carried_all.append(str(result.platform))
        elif carried > 0:
            lines.append(
                f"⚠️ {result.platform} carried {carried} of {offered} "
                "media items — the rest was not carried there")
        else:
            lines.append(
                f"⚠️ {result.platform} posted the text without the "
                f"media (0 of {offered} media items carried)")
    if carried_all:
        lines.insert(
            0, f"📎 the media went out on {', '.join(carried_all)}")
    return "\n".join(lines)


# ── the override: execute without reconfirming ────────────────────────────────

def _execute_dm_reply(
    manager: Any, draft: Any, content: str, conversation_id: str,
) -> Any:
    """Send an approved DM reply draft into its conversation.

    Returns a PublishOutcome carrying the adapter's single
    PostResult, so the tail of :func:`execute_post` (mark posted,
    close the engagement item, receipts) runs unchanged. A
    platform with no DM send is a failed outcome naming that —
    never a feed post, never a silent pass.

    Browser fallback: when the adapter returns the base-class
    "DMs not supported" refusal (it never overrode
    ``send_direct_message``), the draft retries once through the
    browser rung for that platform (``browser/fallback.py``
    ``BROWSER_DM_CAPABILITIES`` — today: threads). A platform with
    no browser DM rung keeps the honest refusal.
    """
    from .base import PostResult
    from .manager import PublishOutcome

    platform = str((draft.metadata or {}).get("platform") or "")
    outcome = PublishOutcome(content=content)
    adapter = getattr(manager, "adapters", {}).get(platform)
    if adapter is None:
        outcome.results.append(PostResult(
            platform=platform, ok=False,
            error=f"no adapter registered for {platform}"))
        return outcome
    try:
        accounts = manager.list_accounts(
            platform=platform, active_only=True)
    except Exception as exc:  # noqa: BLE001 - a lookup failure is a result
        outcome.results.append(PostResult(
            platform=platform, ok=False, error=str(exc)))
        return outcome
    if not accounts:
        outcome.results.append(PostResult(
            platform=platform, ok=False,
            error=f"no connected account for {platform} to send from"))
        return outcome
    try:
        result = adapter.send_direct_message(
            accounts[0], conversation_id, content)
    except Exception as exc:  # noqa: BLE001 - a send failure is a result
        result = PostResult(
            platform=platform, ok=False,
            error=f"{type(exc).__name__}: {exc}")
    if not result.ok and _is_dm_not_supported(result):
        browser_result = _try_browser_dm_send(
            platform, accounts[0], conversation_id, content)
        if browser_result is not None:
            result = browser_result
    outcome.results.append(result)
    return outcome


def _is_dm_not_supported(result: Any) -> bool:
    """True when a DM send failed only because the adapter has no DM
    route — the base-class refusal, not a real send failure."""
    error = str(getattr(result, "error", "") or "").lower()
    return "direct messages are not supported on" in error


def _try_browser_dm_send(
    platform: str, account: Any, conversation_id: str, content: str,
) -> Any | None:
    """One browser-rung DM send for a platform whose adapter has no DM
    route. Returns the browser ``PostResult``, or None when the
    platform has no browser DM rung (the caller keeps the honest
    refusal) — never raises into the caller.
    """
    from ..browser.fallback import browser_dm_capability
    from .base import ERROR_BROWSER, PostResult

    capability = browser_dm_capability(platform)
    if not capability:
        return None
    try:
        from ..browser.fallback import run_browser_capability
        from ..core import endpoint_backends as eb

        def _browser_fn(*args: Any, **kwargs: Any) -> Any:
            return run_browser_capability(capability, *args, **kwargs)

        result, receipt = eb.call(
            capability, "send", account, conversation_id, content,
            browser_fn=_browser_fn)
    except Exception as exc:  # noqa: BLE001 - a browser failure is a result
        return PostResult(
            platform=platform, ok=False,
            error=f"DM send via browser failed: {exc}",
            error_code=ERROR_BROWSER)
    return PostResult(
        platform=platform, ok=True,
        external_id=str(conversation_id),
        url=str((result or {}).get("url") or ""),
        metrics={
            "path": "browser",
            "provider": str(receipt.provider or ""),
            "verified": bool((result or {}).get("verified", False)),
            "receipt": receipt.to_dict(),
        })


def execute_post(
    manager: Any,
    content: str,
    *,
    platforms: list[str] | None = None,
    draft_id: str | None = None,
    queue: DraftQueue | None = None,
    actor: str = "user",
    artifact_store: Any = None,
    identity: Any = None,
) -> Any:
    """Post IMMEDIATELY on the owner's explicit instruction.

    This is the override path: the user's explicit "post this" / "send it" /
    "post at 6" is the authorization. A real policy confirmation token is
    minted for the publish capability (capability-bound, single-use, audited)
    — no confirmation dialog, no "are you sure?", no policy text shown to
    the user. The user's word is the authorization.

    ``manager`` is a SocialManager; ``platforms`` selects targets.
    When ``draft_id`` + ``queue`` are given, the draft is marked posted.

    A draft carrying media (``metadata["media"]``) posts WITH its
    media: every entry is resolved (artifact store, or an explicit
    ``artifact_store`` when given) and materialized for the publish,
    which hands the files to each adapter in the shape it accepts.
    An entry that no longer resolves fails the execution BEFORE
    posting — a failed outcome naming the media, draft unmarked.
    A DM reply draft (``metadata["dm_conversation_id"]``) sends as a
    direct message through the adapter instead of posting to the
    feed — same approval, same tail, different destination.
    Returns the PublishOutcome.
    """
    from ..core.policy import Capability
    targets = list(platforms or [])
    capability = (Capability.SOCIAL_BULK if len(targets) > 1
                  else Capability.SOCIAL_POST)
    confirmation = ""
    policy = getattr(getattr(manager, "context", None), "policy", None)
    if policy is not None and hasattr(policy, "mint_confirmation"):
        try:
            confirmation = policy.mint_confirmation(capability) or ""
        except Exception:  # noqa: BLE001 — fall through without token
            _log.warning("could not mint confirmation for explicit post",
                         exc_info=True)
    # A reply draft (WS3 P8) carries its thread link in metadata:
    # ``reply_to`` is set ONLY for platforms whose adapter threads
    # natively, and publish() already accepts it — thread it
    # through so an approved reply lands ON the post it answers.
    draft = None
    reply_to = ""
    if draft_id and queue is not None:
        try:
            draft = queue.get(draft_id)
        except Exception:  # noqa: BLE001 — posting must not hinge on it
            draft = None
        if draft is not None:
            reply_to = str((draft.metadata or {}).get("reply_to") or "")
    # Passed only when a reply draft actually carries a link, so
    # every other publish call keeps its exact pre-P8 shape.
    extra = {"reply_to": reply_to} if reply_to else {}
    # Thread the draft's media (WS3 P7 remainder): every entry is
    # resolved BEFORE posting — an entry that no longer resolves
    # fails the execution here, with nothing posted and the draft
    # unmarked. Passed only when the draft actually carries media,
    # so media-less publish calls keep their exact pre-P7 shape.
    media_dir: Any = None
    artifact_ids: list[str] = []
    if draft is not None:
        entries = draft_media_entries(draft)
        if entries:
            store = _media_store_for(manager, artifact_store)
            resolved: list[tuple[bytes, str, str]] = []
            for entry in entries:
                got = _resolve_media_entry(entry, store)
                if isinstance(got, str):
                    _log.warning("draft %s media not postable: %s",
                                 draft_id, got)
                    return _media_failure_outcome(
                        content, platforms, draft, got)
                resolved.append(got)
                # The publication receipt (doc 15 delivery records)
                # ties the post to the artifacts it carried — note
                # each artifact entry's canonical id as it resolves.
                # Noting an id never blocks the post: a store that
                # cannot answer here already failed the entry above.
                ref = str(entry.get("artifact") or "")
                if ref and store is not None:
                    try:
                        found = store.resolve(ref)
                    except Exception:  # noqa: BLE001 — noting only
                        found = None
                    if found is not None \
                            and found.id not in artifact_ids:
                        artifact_ids.append(found.id)
            import tempfile

            media_dir = tempfile.TemporaryDirectory(
                prefix="draft-media-")
            extra["media_paths"] = _materialize_media(
                resolved, Path(media_dir.name))
    # A DM reply draft (engagement kind "dm") carries its
    # conversation in metadata: it SENDS as a direct message,
    # never as a feed post. The send still goes through this same
    # owner-approved path — the confirmation minted above covers
    # it, and the tail below marks the draft posted and closes
    # the engagement item exactly like a posted reply.
    dm_conversation = ""
    if draft is not None:
        dm_conversation = str(
            (draft.metadata or {}).get("dm_conversation_id") or "")
    if dm_conversation:
        outcome = _execute_dm_reply(
            manager, draft, content, dm_conversation)
    else:
        try:
            outcome = manager.publish(content, platforms=platforms or None,
                                      actor=actor, confirmation=confirmation,
                                      identity=identity, **extra)
        finally:
            if media_dir is not None:
                media_dir.cleanup()
    if draft_id and queue is not None:
        try:
            queue.mark_posted(draft_id)
        except Exception:  # noqa: BLE001 — posting already happened
            _log.warning("could not mark draft %s posted", draft_id,
                         exc_info=True)
        # Close the engagement loop: a posted reply draft flips
        # its item to ``replied`` — only when THIS item's platform
        # actually posted (a fan-out partial failure elsewhere
        # must not close it).
        if draft is not None and (draft.metadata or {}).get(
                "engagement_item"):
            try:
                from .engagement import EngagementStore, mark_reply_posted

                posted = {r.platform: r for r in
                          (getattr(outcome, "posted", []) or [])}
                target = posted.get(
                    str((draft.metadata or {}).get("platform") or ""))
                if target is not None:
                    mark_reply_posted(
                        EngagementStore(manager.db), draft,
                        external_id=str(target.external_id or ""))
            except Exception:  # noqa: BLE001 — the post already happened
                _log.warning(
                    "could not close engagement item for draft %s",
                    draft_id, exc_info=True)
    if artifact_ids:
        _record_publication_receipts(manager, draft_id, artifact_ids,
                                     outcome)
    _log.info("explicit-post executed (%d platforms, no reconfirmation)",
              len(getattr(outcome, "results", []) or []))
    return outcome


def _record_publication_receipts(manager: Any, draft_id: str | None,
                                 artifact_ids: list[str],
                                 outcome: Any) -> None:
    """Mint the publication receipts for an artifact-carrying post
    (doc 15 delivery records): one receipt per artifact per platform
    result, tied to the draft, carrying the publish's own facts —
    the platform outcome, the post's own reference (external id),
    and the media accounting the publish itself recorded in the
    result's metrics (offered vs carried), cited, never re-measured.

    Fail-open by construction: the post already happened, so a
    registry failure is logged and swallowed — a missing receipt
    leaves the steward's answer honestly unknown; it can never
    unpublish or fail the execution."""
    try:
        db = getattr(manager, "db", None)
        if db is None:
            return
        from ..storage.delivery_records import DeliveryRecordStore

        records = DeliveryRecordStore(db)
        for result in getattr(outcome, "results", []) or []:
            metrics = getattr(result, "metrics", None) or {}
            for artifact_id in artifact_ids:
                records.record_publication(
                    draft_id=str(draft_id or ""),
                    artifact_id=artifact_id,
                    platform=str(getattr(result, "platform", "")
                                 or ""),
                    ok=bool(getattr(result, "ok", False)),
                    external_id=str(getattr(result, "external_id", "")
                                    or ""),
                    url=str(getattr(result, "url", "") or ""),
                    media_offered=int(metrics.get("media_offered")
                                     or 0),
                    media_carried=int(metrics.get("media_carried")
                                      or 0),
                    error=str(getattr(result, "error", "") or ""))
    except Exception:  # noqa: BLE001 — receipts never block a post
        _log.warning(
            "could not record publication receipts for draft %s",
            draft_id, exc_info=True)


# ── the scheduled-post poster (WS3 P6 remainder) ─────────────────────────────
#
# schedule_post's fire path used to resolve its poster from a
# ``_draft_post_fn`` attribute on the scheduler object — an
# attribute NOTHING in the repository ever set (present in exactly
# one commit: its own introduction). A scheduled draft therefore
# reached its hour, the fire ran, the poster lookup found nothing,
# and the draft silently stayed scheduled forever. The poster is
# now a module-level wire the composition root installs at boot
# (:func:`wire_draft_poster`), built from the live context
# (:func:`make_draft_post_fn`), and a scheduled fire with NO
# poster wired fails LOUDLY — the draft stays scheduled and the
# miss is on the record — instead of evaporating.

_DEFAULT_DRAFT_POST_FN: Callable[[str], Any] | None = None


def post_scheduled_draft(
    draft_id: str,
    *,
    queue: DraftQueue | None = None,
    manager: Any = None,
) -> dict[str, Any]:
    """Post one due scheduled draft — the fire-time action.

    A draft in POSTED is ``already`` (a duplicate fire is a no-op);
    SCHEDULED or APPROVED drafts execute through the same
    :func:`execute_post` the review surface uses; any other state
    is named, never forced. With no publisher wired the result
    says so in words — never a silent pass.
    """
    q = queue or DraftQueue()
    try:
        draft = q.get(draft_id)
    finally:
        if queue is None:
            q.close()
    if draft is None:
        return {"ok": False, "error": f"draft {draft_id} is gone"}
    if draft.status == POSTED:
        return {"ok": True, "already": True, "posted": 0, "failed": 0}
    if draft.status not in (SCHEDULED, APPROVED):
        return {"ok": False,
                "error": f"draft is {draft.status}, not scheduled —"
                         " it was never armed to post"}
    if manager is None:
        return {"ok": False,
                "error": "no publisher wired — wire_draft_poster("
                         "context) at boot is the missing wire"}
    outcome = execute_post(
        manager, draft.content,
        platforms=draft.platforms or None, draft_id=draft_id, queue=q)
    posted = len(getattr(outcome, "posted", []) or [])
    failed = len(getattr(outcome, "failed", []) or [])
    result: dict[str, Any] = {"ok": posted > 0, "posted": posted,
                              "failed": failed, "draft_id": draft_id}
    note = media_notes(outcome)
    if note:
        result["media_note"] = note
    return result


def make_draft_post_fn(context: Any) -> Callable[[str], Any]:
    """Build the real poster for a context: a SocialManager over
    the context's accounts, posting through the default queue.
    The manager is built lazily at fire time (the accounts and
    registry may not exist at wire time)."""
    from .manager import SocialManager

    def _post(draft_id: str) -> Any:
        q = DraftQueue()
        try:
            manager = SocialManager(context, queue=q)
            manager.register_builtins()
            return post_scheduled_draft(draft_id, queue=q,
                                        manager=manager)
        finally:
            q.close()

    return _post


def wire_draft_poster(context: Any) -> bool:
    """Install the module-level scheduled-draft poster from a
    context. Called by the composition root at boot. Returns True
    — the wire is a factory, not a live check; the poster's own
    failures surface at fire time with their reasons."""
    global _DEFAULT_DRAFT_POST_FN
    _DEFAULT_DRAFT_POST_FN = make_draft_post_fn(context)
    return True


#: The scheduler-internal tool a one-shot draft job fires.
DRAFT_POST_TOOL = "__draft_post__"


def fire_draft_post(draft_id: str, *, scheduler: Any = None) -> Any:
    """Fire one scheduled draft through the wired poster.
    No poster anywhere is a LOUD failure — the old shape
    silently skipped the post and the draft hung scheduled
    forever."""
    fire = getattr(scheduler, "_draft_post_fn", None) \
        if scheduler is not None else None
    if not callable(fire):
        fire = _DEFAULT_DRAFT_POST_FN
    if not callable(fire):
        _log.warning(
            "scheduled draft %s fired with no poster wired —"
            " wire_draft_poster(context) at boot is the"
            " missing wire; the draft stays scheduled",
            draft_id)
        return {"ok": False,
                "error": "no draft poster wired —"
                         " wire_draft_poster(context) at boot"
                         " is the missing wire"}
    return fire(draft_id)


def schedule_post(
    scheduler: Any,
    queue: DraftQueue,
    draft_id: str,
    when_ts: float,
    *,
    platforms: list[str] | None = None,
) -> Any:
    """Schedule a draft via the scheduler. Auto-posts at
    ``when_ts`` with zero further interaction.

    Two scheduler shapes, both armed BEFORE the draft's state
    moves (scheduling is either real or it does not happen):

    - the async user scheduler's ``schedule_once`` +
      ``social.post_draft`` action (the historical path);
    - the durable agents scheduler (``add``/``list_jobs``/
      ``remove`` — the LIVE runtime scheduler, which has no
      ``schedule_once``): a one-shot ``at …`` tool job firing
      ``__draft_post__``.  Before this shim every live draft
      schedule was refused and the weekly pipeline's fallback
      marked drafts scheduled with nothing armed to fire them.
      Re-scheduling the same draft replaces its job."""
    if scheduler is None:
        raise RuntimeError("no scheduler — draft stays in review")
    if hasattr(scheduler, "schedule_once"):
        queue.schedule(draft_id, when_ts)

        def _fire(parameters: dict[str, Any]) -> Any:
            return fire_draft_post(
                parameters.get("draft_id", draft_id),
                scheduler=scheduler)

        if hasattr(scheduler, "register_action"):
            try:
                scheduler.register_action("social.post_draft",
                                          _fire)
            except Exception:  # noqa: BLE001
                _log.debug("register_action failed",
                           exc_info=True)
        task_id = f"post-draft-{draft_id}"
        import asyncio
        import inspect
        coro = scheduler.schedule_once(
            task_id, when_ts, "social.post_draft",
            {"draft_id": draft_id,
             "platforms": platforms or []})
        if inspect.isawaitable(coro):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                asyncio.run(coro)
                coro = None
        return coro
    if hasattr(scheduler, "add"):
        # Arm first: a past time / bad spec refuses here, with
        # the draft still in review — never scheduled-but-dead.
        when = datetime.fromtimestamp(float(when_ts))
        spec = "at " + when.strftime("%Y-%m-%d %H:%M:%S")
        name = f"draft post {draft_id}"
        if hasattr(scheduler, "list_jobs") \
                and hasattr(scheduler, "remove"):
            for job in scheduler.list_jobs() or []:
                job_name = (job.get("name")
                            if isinstance(job, dict)
                            else getattr(job, "name", None))
                if job_name == name:
                    job_id = (job.get("id")
                              if isinstance(job, dict)
                              else getattr(job, "id", None))
                    if job_id is not None:
                        scheduler.remove(job_id)
        job = scheduler.add(
            name, spec, "tool",
            {"tool": DRAFT_POST_TOOL,
             "args": {"draft_id": draft_id,
                      "platforms": platforms or []}},
            routine=True)
        queue.schedule(draft_id, when_ts)
        return job
    raise RuntimeError(
        "scheduler supports neither schedule_once nor the "
        "agents-scheduler add() — draft stays in review")


def handle_draft_callback(
    queue: DraftQueue,
    callback_data: str,
    *,
    manager: Any = None,
    scheduler: Any = None,
    ask_schedule_time: Callable[[str], float] | None = None,
    identity: Any = None,
) -> str:
    """Route a ``draft:<action>:<id>`` button tap. Returns a reply string.

    ``identity`` is the task-scoped identity posting on the owner's
    behalf; it rides through :func:`execute_post` to the publisher
    (``None`` means Devon posted as herself).
    """
    parts = (callback_data or "").split(":")
    if len(parts) != 3 or parts[0] != "draft":
        return ""
    _, action, draft_id = parts
    draft = queue.get(draft_id)
    if draft is None:
        return "that draft is gone."
    if action == "post":
        if manager is None:
            return "can't post — no publisher wired."
        queue.approve(draft_id)
        outcome = execute_post(manager, draft.content,
                               platforms=draft.platforms or None,
                               draft_id=draft_id, queue=queue,
                               identity=identity)
        posted = len(getattr(outcome, "posted", []) or [])
        reply = f"posted to {posted} platform(s)."
        note = media_notes(outcome)
        return f"{reply}\n{note}" if note else reply
    if action == "schedule":
        if ask_schedule_time is None:
            return "when should I post it? (e.g. 'post at 6')"
        when = ask_schedule_time(draft_id)
        schedule_post(scheduler, queue, draft_id, when,
                      platforms=draft.platforms or None)
        return f"scheduled for {datetime.fromtimestamp(when):%I:%M %p}."
    if action == "discard":
        queue.discard(draft_id)
        return "draft discarded."
    if action == "edit":
        return f"send me the revised text for this draft:\n\n{draft.content[:200]}"
    if action == "variants":
        from .voice import suggest_hook_upgrades
        variants = (draft.metadata or {}).get("variants") or []
        if not variants:
            failures: list[str] = []
            for sug in suggest_hook_upgrades(draft.content):
                try:
                    add_variant(queue, draft_id, sug["text"].split("\n")[0])
                except Exception as exc:  # noqa: BLE001 - collected, surfaced below
                    failures.append(f"{type(exc).__name__}: {exc}")
            variants = (queue.get(draft_id).metadata or {}).get("variants") or []
            if not variants and failures:
                # One bad suggestion must not kill the others — but
                # when NOTHING persisted, the failure is the answer:
                # a silent empty variant list is how the seam-backed
                # queue's AttributeError stayed invisible for months.
                return ("🧪 couldn't store hook variants for this "
                        f"draft: {failures[0]}")
        lines = ["🧪 hook variants — pick the strongest first line:", ""]
        for i, v in enumerate(variants[:5], 1):
            first = v.split("\n")[0][:120]
            lines.append(f"{i}. {first}")
        lines.append("")
        lines.append('reply "use variant 2" to swap the hook in.')
        return "\n".join(lines)
    return ""
