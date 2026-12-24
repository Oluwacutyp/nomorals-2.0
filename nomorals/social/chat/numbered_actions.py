"""Numbered-action fallback for surfaces with truly no buttons.

Wave 64 (owner correction: decorative commands are not a fix).
SMS, the local console and the web console cannot render a
keyboard. Their replies used to degrade buttons into copyable
``/command`` text the owner had to copy, paste and send — a
decorative command, not an action. The honest fallback for a
buttonless surface is a numbered list the user answers with one
digit: ``1`` runs the first action. This module is that seam:

* :func:`render_numbered` turns a keyboard into ``1. Label``
  lines (no command text to copy) and registers the actions
  against the chat;
* :func:`resolve_numbered` maps a bare-number reply in that
  chat back to the command text, exactly once (the pending set
  is consumed on use), inside a short TTL so a stray digit in
  later conversation is never hijacked.

Registration is chat-scoped: the actions were shown to that
chat, and the resolved command still passes every downstream
gate (caller_may_run, confirm flows) exactly as if typed.
Surfaces WITH buttons (Telegram bot, WhatsApp, Discord) never
register here — they render the real keyboard.
"""

from __future__ import annotations

import threading
import time
from typing import Any

#: How long a numbered list stays answerable.
TTL_SECONDS = 600.0
#: Cap so an SMS stays readable; extra actions are dropped, named.
MAX_ACTIONS = 9

_lock = threading.Lock()
_pending: dict[str, tuple[float, list[tuple[str, str]]]] = {}


def _flatten(buttons: Any) -> list[tuple[str, str]]:
    flat: list[tuple[str, str]] = []
    for row in buttons or []:
        for item in row or []:
            try:
                if isinstance(item, dict):
                    label = str(item.get("label")
                                or item.get("text") or "")
                    data = str(item.get("data")
                               or item.get("callback_data") or "")
                else:
                    label, data = item
                    label, data = str(label or ""), str(data or "")
            except (TypeError, ValueError):
                continue
            if data and not data.startswith(("http://", "https://")):
                flat.append((label or data, data))
    return flat


def render_numbered(text: str, buttons: Any, chat_key: str,
                    *, now: float | None = None) -> str:
    """``text`` + a numbered action list; registers the actions.

    URL buttons ride as tappable link lines (a URL is actionable
    as text); command buttons become ``N. Label`` only — the
    command itself never prints for copying. Idempotent-ish: a
    text already ending in this block passes through."""
    flat = _flatten(buttons)
    urls: list[str] = []
    for row in buttons or []:
        for item in row or []:
            data = ""
            label = ""
            try:
                if isinstance(item, dict):
                    label = str(item.get("label")
                                or item.get("text") or "")
                    data = str(item.get("data")
                               or item.get("callback_data") or "")
                else:
                    label, data = str(item[0] or ""), str(item[1] or "")
            except (TypeError, ValueError, IndexError):
                continue
            if data.startswith(("http://", "https://")):
                urls.append(f"{label} — {data}" if label else data)
    if not flat and not urls:
        return text
    shown = flat[:MAX_ACTIONS]
    if chat_key and shown:
        with _lock:
            _pending[str(chat_key)] = (
                (now if now is not None else time.time()), shown)
    lines: list[str] = []
    if shown:
        lines.append("Reply with a number:")
        lines += [f"{i}. {label}"
                  for i, (label, _d) in enumerate(shown, 1)]
        if len(flat) > len(shown):
            lines.append(f"(+{len(flat) - len(shown)} more — "
                         "ask for the full list)")
    lines += urls
    block = "\n\n" + "\n".join(lines)
    body = _strip_copyable_section(str(text or ""))
    if body.rstrip().endswith(block.strip()):
        return body
    return (body.rstrip() + block) if body.strip() else block.lstrip("\n")


def _strip_copyable_section(text: str) -> str:
    """Drop a legacy "copyable commands" block: the numbered
    list replaces it, so the copy-paste text must not ride
    alongside (wave 64)."""
    if "copyable commands" not in text:
        return text
    out: list[str] = []
    skipping = False
    for line in text.splitlines():
        if "copyable commands" in line:
            skipping = True
            continue
        if skipping:
            if line.strip().startswith("╰"):
                out.append(line)
                skipping = False
            continue
        out.append(line)
    return "\n".join(out).rstrip()


def resolve_numbered(chat_key: str, text: str,
                     *, now: float | None = None) -> str | None:
    """The command a bare-number reply selects, or None.

    Consumes the pending set on a hit (exactly-once: the same
    digit sent twice runs the action once, the second is plain
    conversation). Expired or out-of-range digits resolve to
    None and leave ordinary chat untouched."""
    raw = str(text or "").strip()
    if not raw.isdigit() or not chat_key:
        return None
    ts = now if now is not None else time.time()
    with _lock:
        entry = _pending.get(str(chat_key))
        if entry is None:
            return None
        registered_at, actions = entry
        if ts - registered_at > TTL_SECONDS:
            _pending.pop(str(chat_key), None)
            return None
        idx = int(raw) - 1
        if idx < 0 or idx >= len(actions):
            return None
        _pending.pop(str(chat_key), None)
    data = actions[idx][1]
    return data if data.startswith("/") else f"/{data}"


def pending_count(chat_key: str) -> int:
    with _lock:
        entry = _pending.get(str(chat_key))
        return len(entry[1]) if entry else 0


def clear(chat_key: str = "") -> None:
    """Drop one chat's pending set (or all — tests)."""
    with _lock:
        if chat_key:
            _pending.pop(str(chat_key), None)
        else:
            _pending.clear()
