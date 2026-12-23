"""Telegram gap department (wave 26): checklists, message effects,
link-preview control, deep links / start parameters, protected
content, Login-widget verification, suggested posts.

Bot API-shaped payloads over the shared fake-able transport (method
names are the real Bot API verbs a bot leg would POST).  Pure-logic
legs (deep-link parse/build, login-widget HMAC) need no transport at
all and are exact; send legs are code-side only until wired into
``social/chat/telegram.py`` and live-proofed — hence ``partial``.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, quote, urlparse

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = ["TelegramGapService", "Checklist", "ChecklistTask",
           "LinkPreviewOptions", "DeepLink", "build_deep_link",
           "build_startapp_link", "parse_deep_link", "parse_start_payload",
           "verify_login_widget", "FakeTransport"]

_BOT_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
_START_PARAM = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_CHECKLIST_TASKS = 30


# --------------------------------------------------------------- checklists

@dataclass
class ChecklistTask:
    task_id: int
    text: str
    completed: bool = False
    completed_by: Optional[str] = None


@dataclass
class Checklist:
    title: str
    tasks: list[ChecklistTask]
    others_can_add_tasks: bool = False
    others_can_mark_tasks_as_done: bool = True

    def progress(self) -> tuple[int, int]:
        return sum(t.completed for t in self.tasks), len(self.tasks)

    def to_payload(self) -> dict[str, Any]:
        """Bot API InputChecklist shape."""
        return {"title": self.title,
                "tasks": [{"id": t.task_id, "text": t.text}
                          for t in self.tasks],
                "others_can_add_tasks": self.others_can_add_tasks,
                "others_can_mark_tasks_as_done":
                    self.others_can_mark_tasks_as_done}


def build_checklist(title: str, task_texts: list[str], **kwargs: Any
                    ) -> Checklist:
    if not task_texts:
        raise GapError("checklist needs at least one task")
    if len(task_texts) > MAX_CHECKLIST_TASKS:
        raise GapError(f"checklist caps at {MAX_CHECKLIST_TASKS} tasks")
    tasks = [ChecklistTask(i + 1, require_text(t, "task", max_len=100))
             for i, t in enumerate(task_texts)]
    return Checklist(require_text(title, "title", max_len=255), tasks,
                     **kwargs)


# ------------------------------------------------------------ link preview

@dataclass(frozen=True)
class LinkPreviewOptions:
    """Bot API link_preview_options (disable / prefer size / above)."""
    is_disabled: bool = False
    url: Optional[str] = None
    prefer_small_media: bool = False
    prefer_large_media: bool = False
    show_above_text: bool = False

    def __post_init__(self) -> None:
        if self.prefer_small_media and self.prefer_large_media:
            raise GapError("prefer_small_media and prefer_large_media "
                           "are mutually exclusive")
        if self.is_disabled and (self.prefer_small_media
                                 or self.prefer_large_media
                                 or self.show_above_text):
            raise GapError("disabled link preview cannot prefer media "
                           "or show above text")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"is_disabled": self.is_disabled}
        if self.url:
            payload["url"] = self.url
        for key in ("prefer_small_media", "prefer_large_media",
                    "show_above_text"):
            if getattr(self, key):
                payload[key] = True
        return payload


# --------------------------------------------------------------- deep links

@dataclass(frozen=True)
class DeepLink:
    kind: str                    # start | startapp | startgroup | share
    bot_username: str
    payload: str = ""            # the start_param / startapp value
    attribution: dict[str, str] = field(default_factory=dict)

    @property
    def referral(self) -> Optional[str]:
        return self.attribution.get("ref")


def _attribution(payload: str) -> dict[str, str]:
    """``ref_<who>__src_<where>`` style payload -> attribution dict."""
    out: dict[str, str] = {}
    for part in payload.split("__"):
        if "_" in part:
            key, _, value = part.partition("_")
            if key and value:
                out[key] = value
    return out


def _check_bot(bot_username: str) -> str:
    bot = bot_username.lstrip("@")
    if not _BOT_USERNAME.match(bot):
        raise GapError(f"invalid bot username {bot_username!r}")
    return bot


def _check_param(param: str) -> str:
    if param and not _START_PARAM.match(param):
        raise GapError("start_param must be 1-64 chars of [A-Za-z0-9_-] "
                       "(Bot API limit); encode anything richer")
    return param


def build_deep_link(bot_username: str, start_param: str = "", *,
                    group: bool = False) -> str:
    bot, param = _check_bot(bot_username), _check_param(start_param)
    key = "startgroup" if group else "start"
    return f"https://t.me/{bot}" + (f"?{key}={quote(param)}" if param
                                    else "")


def build_startapp_link(bot_username: str, startapp: str = "", *,
                        app_short_name: str = "") -> str:
    bot, param = _check_bot(bot_username), _check_param(startapp)
    path = f"https://t.me/{bot}" + (f"/{app_short_name}"
                                    if app_short_name else "")
    return path + (f"?startapp={quote(param)}" if param else "")


def parse_deep_link(url: str) -> DeepLink:
    parsed = urlparse(url)
    if parsed.netloc not in ("t.me", "telegram.me", "www.t.me"):
        raise GapError(f"not a Telegram deep_link host: {parsed.netloc!r}")
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        raise GapError("deep_link carries no bot username")
    query = parse_qs(parsed.query)
    for key, kind in (("start", "start"), ("startapp", "startapp"),
                      ("startgroup", "startgroup")):
        if key in query:
            payload = _check_param(query[key][0])
            return DeepLink(kind, _check_bot(parts[0]), payload,
                            _attribution(payload))
    return DeepLink("start", _check_bot(parts[0]))


def parse_start_payload(text: str) -> Optional[DeepLink]:
    """``/start ref_alice`` (optionally ``/start@Bot ref_alice``)."""
    match = re.match(r"^/start(?:@(\S+))?(?:\s+(\S+))?\s*$", text.strip())
    if not match:
        return None
    payload = _check_param(match.group(2) or "")
    return DeepLink("start", match.group(1) or "", payload,
                    _attribution(payload))


# ------------------------------------------------------------- login widget

def verify_login_widget(data: dict[str, Any], bot_token: str, *,
                        max_age_s: float = 86400,
                        now: Optional[float] = None) -> bool:
    """Telegram Login widget verification (exact platform algorithm):
    secret = SHA256(bot_token); HMAC-SHA256 over the sorted
    ``key=value`` data-check-string; auth_date freshness window.
    The token is used transiently and never stored or logged."""
    supplied = str(data.get("hash", ""))
    if not supplied or not bot_token:
        return False
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data)
                      if k != "hash")
    secret = hashlib.sha256(bot_token.encode()).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied):
        return False
    try:
        auth_date = float(data.get("auth_date", 0))
    except (TypeError, ValueError):
        return False
    now = time.time() if now is None else now
    return 0 <= now - auth_date <= max_age_s


# ------------------------------------------------------------------ service

class TelegramGapService:
    def __init__(self, transport: Optional[GapTransport] = None, *,
                 bot_username: str = "") -> None:
        self.transport = transport or FakeTransport()
        self.bot_username = _check_bot(bot_username) if bot_username else ""
        self.checklists: dict[str, Checklist] = {}
        self.effects: dict[str, str] = {}       # name -> message_effect_id
        self._start_handlers: dict[str, Callable[[DeepLink], Any]] = {}

    # checklists -----------------------------------------------------
    def send_checklist(self, chat_id: Any, title: str,
                       task_texts: list[str], **kwargs: Any
                       ) -> dict[str, Any]:
        checklist = build_checklist(title, task_texts, **kwargs)
        resp = self.transport.request("sendChecklist", {
            "chat_id": require_id(chat_id, "chat_id"),
            "checklist": checklist.to_payload()})
        message_id = response_id(resp)
        if message_id:
            self.checklists[message_id] = checklist
        return {"message_id": message_id, "checklist": checklist}

    def toggle_checklist_task(self, message_id: str, task_id: int, *,
                              completed: bool = True,
                              by_user: str = "") -> Checklist:
        checklist = self.checklists.get(str(message_id))
        if checklist is None:
            raise GapError(f"unknown checklist message {message_id!r}")
        task = next((t for t in checklist.tasks if t.task_id == task_id),
                    None)
        if task is None:
            raise GapError(f"checklist has no task {task_id}")
        self.transport.request("editChecklist", {
            "message_id": str(message_id),
            "checklist": checklist.to_payload(),
            "task_update": {"id": task_id, "completed": completed,
                            "completed_by": by_user or None}})
        task.completed = completed
        task.completed_by = by_user or None
        return checklist

    # message effects --------------------------------------------------
    def register_effect(self, name: str, message_effect_id: str) -> None:
        """Register a real platform effect id under a friendly name.
        Ids are never fabricated here — they come from the platform /
        owner config (an invented id would fail or misfire live)."""
        effect_id = require_text(message_effect_id, "message_effect_id",
                                 max_len=64)
        if not effect_id.isdigit():
            raise GapError("message_effect_id must be the platform's "
                           "numeric id")
        self.effects[require_text(name, "name", max_len=64)] = effect_id

    def send_with_effect(self, chat_id: Any, text: str, effect: str
                         ) -> dict[str, Any]:
        effect_id = self.effects.get(effect, effect)
        if not str(effect_id).isdigit():
            raise GapError(f"unknown message effect {effect!r}; register "
                           "its platform id first")
        resp = self.transport.request("sendMessage", {
            "chat_id": require_id(chat_id, "chat_id"),
            "text": require_text(text, "text"),
            "message_effect_id": str(effect_id)})
        return {"message_id": response_id(resp),
                "message_effect_id": str(effect_id)}

    # link preview + protected content --------------------------------
    def send_text(self, chat_id: Any, text: str, *,
                  link_preview: Optional[LinkPreviewOptions] = None,
                  protect_content: bool = False,
                  disable_web_page_preview: bool = False
                  ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "chat_id": require_id(chat_id, "chat_id"),
            "text": require_text(text, "text")}
        if disable_web_page_preview and link_preview is None:
            link_preview = LinkPreviewOptions(is_disabled=True)
        if link_preview is not None:
            params["link_preview_options"] = link_preview.to_payload()
        if protect_content:
            params["protect_content"] = True
        resp = self.transport.request("sendMessage", params)
        return {"message_id": response_id(resp), "params": params}

    def send_protected(self, chat_id: Any, text: str) -> dict[str, Any]:
        """Protected content (no-forward) send."""
        return self.send_text(chat_id, text, protect_content=True)

    @staticmethod
    def may_forward(message: dict[str, Any]) -> bool:
        """Respect inbound protected/no-forward semantics."""
        return not (message.get("protect_content")
                    or message.get("protected_content")
                    or message.get("no_forward")
                    or message.get("has_protected_content"))

    # deep links ---------------------------------------------------------
    def deep_link(self, start_param: str = "", **kwargs: Any) -> str:
        if not self.bot_username:
            raise GapError("bot_username not configured")
        return build_deep_link(self.bot_username, start_param, **kwargs)

    def on_start(self, prefix: str,
                 handler: Callable[[DeepLink], Any]) -> None:
        self._start_handlers[prefix] = handler

    def route_start(self, text: str) -> Optional[Any]:
        """Dispatch ``/start <payload>`` to the longest-prefix handler,
        with attribution intact; unhandled payloads return None."""
        link = parse_start_payload(text)
        if link is None:
            return None
        matches = [p for p in self._start_handlers
                   if link.payload.startswith(p)]
        if not matches:
            return None
        return self._start_handlers[max(matches, key=len)](link)

    # suggested posts ------------------------------------------------------
    def approve_suggested_post(self, chat_id: Any, message_id: Any, *,
                               send_date: Optional[int] = None
                               ) -> dict[str, Any]:
        params: dict[str, Any] = {"chat_id": require_id(chat_id, "chat_id"),
                                  "message_id": require_id(message_id,
                                                           "message_id")}
        if send_date is not None:
            params["send_date"] = int(send_date)
        resp = self.transport.request("approveSuggestedPost", params)
        return {"ok": bool(resp.get("ok", True)), "params": params}

    def decline_suggested_post(self, chat_id: Any, message_id: Any, *,
                               comment: str = "") -> dict[str, Any]:
        params: dict[str, Any] = {"chat_id": require_id(chat_id, "chat_id"),
                                  "message_id": require_id(message_id,
                                                           "message_id")}
        if comment:
            params["comment"] = require_text(comment, "comment",
                                             max_len=1024)
        resp = self.transport.request("declineSuggestedPost", params)
        return {"ok": bool(resp.get("ok", True)), "params": params}
