"""Conversation-text exports: the /convtexts source adapter.

/channeltexts reads a channel's stored archive; /convtexts reads a
conversation's live history — a DM or a group on Telegram, Discord
or WhatsApp — and hands the SAME row shape to the SAME exporter
(``channeltexts.filter_rows`` → ``plan_bundle`` → ``render_export``),
so there is one exporter and one bundle shape, not two.

A row is a channeltexts row: kind text/media/own, text, ts,
source_id (the platform message id), media_kind, path (a local
file when one is in hand), poster_name (the sender's display
name), platform, counterpart_id (the conversation id), account.
The sender display falls back honestly when the history verb
carries no name: an outgoing message is "You"; an incoming DM
message is the conversation's name; an incoming group message
with only an id is "sender <id>" — an id, never an invented name.

Conversations are a live read + export, not an archive build:
unlike channel posts (which the sighting funnel already archives
live), nothing here writes DMs into the vault — the pull reads
the adapter's history verb and the export is the file.
"""

from __future__ import annotations

import os
import tempfile
from typing import Any

from .base import ChatMessage

#: The default history read depth when --pull carries no number
#: of its own — the same bound as /channeltexts --pull.
DEFAULT_PULL = 100
MAX_PULL = 500


def sender_display(msg: ChatMessage, *, conv_name: str,
                   is_group: bool) -> str:
    """Who a history row speaks as, in the export's words."""
    if str(getattr(msg, "sender", "") or "").strip():
        return str(msg.sender).strip()
    if not bool(getattr(msg, "incoming", True)):
        return "You"
    if not is_group:
        return str(conv_name or "").strip() or "Them"
    sender_id = str(getattr(msg, "sender_id", "") or "").strip()
    if sender_id:
        return f"sender {sender_id}"
    return "Someone"


def history_row_to_row(msg: ChatMessage, *, platform: str,
                       conv_id: str, conv_name: str
                       ) -> dict[str, Any]:
    """One adapter history message -> one channeltexts row.
    Group vs DM comes from the message's own chat kind, so a
    group row without a sender name falls back to its id
    while a DM row falls back to the counterpart's name."""
    is_group = str(getattr(getattr(msg, "chat", None), "kind", "")
                   or "") == "group"
    media = list(getattr(msg, "media", None) or [])
    media_kind = str(getattr(media[0], "kind", "") or "") \
        if media else "text"
    path = str(getattr(media[0], "path", "") or "") \
        if media else ""
    own = not bool(getattr(msg, "incoming", True))
    # Journal-style kinds, so the shared row_class reads them:
    # "conversation_posted" -> own, "conversation_post" -> the
    # media/path fall-through (text vs media).
    kind = "conversation_posted" if own else "conversation_post"
    poster = "You" if own else sender_display(
        msg, conv_name=conv_name, is_group=is_group)
    return {
        "kind": kind,
        "text": str(getattr(msg, "text", "") or ""),
        "ts": float(getattr(msg, "ts", 0.0) or 0.0),
        "source_id": str(getattr(msg, "message_id", "") or ""),
        "media_kind": media_kind or "text",
        "path": path,
        "poster_name": poster,
        "platform": str(platform or ""),
        "counterpart_id": str(conv_id or ""),
        "account": "",
    }


def download_row_media(adapter: Any, ref: Any,
                       rows: list[dict[str, Any]],
                       tmpdir: str | None = None
                       ) -> tuple[int, int, str | None]:
    """Download Telegram media for converted rows that name an
    attachment with no local file yet, into a scratch dir the
    caller removes after the ZIP is built.  Returns (downloaded,
    failed, tmpdir): a failed download never blocks the text —
    the row exports text-only and the caller reports the count.
    Rows that already carry a local path (WhatsApp bridge media)
    are left alone; rows with no media are skipped."""
    download = getattr(adapter, "download_message_media", None)
    if not callable(download):
        return 0, 0, None
    made_tmpdir = tmpdir is None
    ok = 0
    fail = 0
    for row in rows:
        if str(row.get("path") or ""):
            continue
        if str(row.get("media_kind") or "text") in ("", "text"):
            continue
        message_id = str(row.get("source_id") or "")
        if not message_id:
            fail += 1
            continue
        if tmpdir is None:
            tmpdir = tempfile.mkdtemp(prefix="convtexts-pull-")
        try:
            got = str(download(ref, message_id, tmpdir) or "")
        except Exception:  # noqa: BLE001 - "" is the answer
            got = ""
        if got and os.path.exists(got):
            row["path"] = got
            ok += 1
        else:
            fail += 1
    return ok, fail, tmpdir if made_tmpdir else None
