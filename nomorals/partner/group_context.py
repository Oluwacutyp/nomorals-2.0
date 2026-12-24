"""Group full-context assembly: read the room before replying.

Owner correction (2026-12-14): in a group, Devon must not latch onto
one message and answer it in isolation — the rest of the conversation
then sounds off. Before any group reply is decided or generated, the
recent group conversation is assembled as a bounded, speaker-attributed
transcript (who said what, what the triggering message replies to,
who is active, where she last spoke) and injected into the prompt.
The history turns themselves also carry speaker prefixes in groups
(``PartnerBrain._history(attribute_speakers=True)``), because provider
``name`` fields are dropped by several rungs — attribution must live
in the content the model actually reads.

Boundary: this reads ONLY the group's own persisted history. No owner
facts, no cross-chat memory, no internal markers (``__owner__`` is
rendered as a person, never the marker). Restricted and unrestricted
groups both get it — it is the room she is standing in, not private
context.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

__all__ = ["build_group_context", "recent_texts", "speaker_label",
           "MAX_MESSAGES", "MAX_CHARS"]

MAX_MESSAGES = 40
MAX_CHARS = 6000
_PER_MESSAGE_CHARS = 400


def speaker_label(name: str, role: str) -> str:
    """Human label for a history row; internal markers never surface."""
    if role == "assistant":
        return "You"
    label = str(name or "").strip()
    if not label or label == "__owner__":
        return "Someone in the group" if not label else "Peace"
    return label[:40]


def _usable(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    out = []
    for row in rows:
        if row.get("role") not in {"user", "assistant"}:
            continue
        if not str(row.get("content") or "").strip():
            continue
        out.append(row)
    return out


def recent_texts(rows: Sequence[Mapping[str, Any]], *,
                 limit: int = 10) -> list[str]:
    """Last ``limit`` message texts, oldest first — the room's topic,
    for recall/background queries that used to see one message only."""
    usable = _usable(rows)
    return [str(r["content"]).strip()[:_PER_MESSAGE_CHARS]
            for r in usable[-limit:]] if limit > 0 else []


def build_group_context(
    rows: Sequence[Mapping[str, Any]],
    *,
    current_sender: str = "",
    current_text: str = "",
    reply_to_sender: str = "",
    reply_to_text: str = "",
    max_messages: int = MAX_MESSAGES,
    max_chars: int = MAX_CHARS,
) -> list[str]:
    """Bounded speaker-attributed room transcript as prompt lines.

    ``rows`` are persisted history rows (oldest first, current message
    excluded by the caller). The newest turns win the budget; the
    header names the current speaker and reply target so the reply
    lands in the conversation that actually happened.
    """
    usable = _usable(rows)[-max_messages:] if max_messages > 0 else []
    transcript: list[str] = []
    used = 0
    for row in reversed(usable):
        text = str(row["content"]).strip()[:_PER_MESSAGE_CHARS]
        line = f"{speaker_label(str(row.get('name') or ''), str(row['role']))}: {text}"
        if used + len(line) > max_chars and transcript:
            break
        transcript.append(line)
        used += len(line)
    transcript.reverse()

    speakers: list[str] = []
    for row in usable:
        label = speaker_label(str(row.get("name") or ""), str(row["role"]))
        if label not in speakers and label != "You":
            speakers.append(label)
    since_spoke = None
    for i, row in enumerate(reversed(usable)):
        if row["role"] == "assistant":
            since_spoke = i
            break

    sender = str(current_sender or "").strip() or "Someone in the group"
    if sender == "__owner__":
        sender = "Peace"
    lines = [
        "Group room context — you have been in this conversation; "
        "read the whole room below before replying, and answer the "
        "conversation, not just the last message.",
    ]
    if speakers:
        lines.append("People talking here recently: "
                     + ", ".join(speakers[-8:]) + ".")
    if since_spoke is None:
        lines.append("You have not spoken in this stretch yet.")
    elif since_spoke > 0:
        lines.append(f"You last spoke {since_spoke} message(s) ago.")
    if transcript:
        lines.append("Recent conversation (oldest first):")
        lines.extend(transcript)
    if reply_to_text.strip():
        # Wave 29: quoted numbers never enter the prompt, so
        # Devon cannot echo a member's phone into the group.
        from ..social.chat.notification_ledger import (
            redact_phones)

        reply_to_text = redact_phones(reply_to_text)
        who = redact_phones(
            str(reply_to_sender or "").strip()) or "someone"
        if who == "__owner__":
            who = "Peace"
        lines.append(f"The message you are answering is {sender} "
                     f"replying to {who}: "
                     f"\"{reply_to_text.strip()[:_PER_MESSAGE_CHARS]}\"")
    lines.append(f"Now {sender} says: \"{str(current_text).strip()[:_PER_MESSAGE_CHARS]}\"")
    return lines
