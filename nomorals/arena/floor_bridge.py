"""Runtime bridge bind for the Devon living floor (wave9).

Wave8 built the floor's bridge consumer + anti handlers against
an abstract executor; nothing bound it to the live WhatsApp
adapter, so .bridgedrain/anticall/antichannel could never run
on the owner's account.  This module is that bind:

* ``whatsapp_executor(adapter)`` maps floor bridge verbs onto
  the adapter's real verbs (reject_call / admin_delete / send /
  group_members_update / history+admin_delete for purge/clean).
  Unknown verbs and missing ids refuse by name — never fake-ok.
* ``route_bridge_event`` is the live intake: raw bridge dicts
  AND adapter ChatMessage shapes (call_offer/status_post
  service meta, channel forwards, group messages) normalized
  into ``Floor.handle_bridge_event``.
* Personal-surface gate, composed here so every caller gets
  it: sticky owner stop -> observe-only (no adapter call, no
  queue row); degraded/no-model brain -> observe-only.  The
  gates are callables or bools, read fresh per event so a stop
  order lands immediately and stays sticky until lifted.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

__all__ = ["whatsapp_executor", "route_bridge_event",
           "bind_runtime_bridge", "normalize_bridge_event"]


def _gate(value: Any, *args: Any) -> bool:
    if callable(value):
        try:
            return bool(value(*args))
        except TypeError:
            return bool(value())
    return bool(value)


def _chat_ref(chat_id: str):
    from ..social.chat.base import ChatKind, ChatRef
    kind = (ChatKind.GROUP if str(chat_id).endswith("@g.us")
            else ChatKind.CHANNEL
            if str(chat_id).endswith("@newsletter")
            else ChatKind.DM)
    return ChatRef(platform="whatsapp", chat_id=str(chat_id),
                   kind=kind)


def _verdict(res: Any) -> dict[str, Any]:
    if isinstance(res, dict):
        out = {"ok": bool(res.get("ok"))}
        if res.get("error"):
            out["error"] = str(res["error"])
        if res.get("message_id"):
            out["message_id"] = str(res["message_id"])
        return out
    if isinstance(res, bool):
        return {"ok": res}
    ok = bool(getattr(res, "ok", False))
    out: dict[str, Any] = {"ok": ok}
    if getattr(res, "message_id", ""):
        out["message_id"] = str(res.message_id)
    if not ok and getattr(res, "error", ""):
        out["error"] = str(res.error)
    return out


def whatsapp_executor(adapter: Any, *, owner_stopped: Any = False,
                      brain_ok: Any = True) -> Callable:
    """Floor bridge executor over the live WhatsApp adapter."""

    def execute(action: dict[str, Any]) -> dict[str, Any]:
        if _gate(owner_stopped, "whatsapp"):
            return {"ok": False,
                    "error": "owner stop standing — personal "
                             "surface observe-only, bridge "
                             "action not executed"}
        if not _gate(brain_ok):
            return {"ok": False,
                    "error": "brain degraded — personal "
                             "surface observe-only, bridge "
                             "action not executed"}
        cmd = str(action.get("cmd") or "")
        chat_id = str(action.get("chat") or "")
        try:
            if cmd == "reject_call":
                return _verdict(adapter.reject_call(
                    str(action.get("call_id") or ""),
                    str(action.get("from") or "")))
            if cmd == "message_delete":
                mid = str(action.get("message_id") or "")
                if not mid:
                    return {"ok": False,
                            "error": "message_delete needs a "
                                     "message_id (quoted "
                                     "message id not carried)"}
                return _verdict(adapter.admin_delete(
                    _chat_ref(chat_id), mid))
            if cmd == "send_message":
                return _verdict(adapter.send(
                    _chat_ref(chat_id),
                    str(action.get("text") or "")))
            if cmd == "member_remove":
                member = str(action.get("member")
                             or action.get("target") or "")
                if not member:
                    return {"ok": False,
                            "error": "member_remove needs a "
                                     "member jid"}
                return _verdict(adapter.group_members_update(
                    chat_id, "remove", [member]))
            if cmd in ("message_purge", "message_clean"):
                return _purge(adapter, action, chat_id,
                              clean=cmd == "message_clean")
        except Exception as exc:  # noqa: BLE001 - named refusal
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": False,
                "error": f"unknown bridge verb {cmd!r} — "
                         "not executed"}

    return execute


def _purge(adapter: Any, action: dict[str, Any], chat_id: str,
           *, clean: bool) -> dict[str, Any]:
    """Purge = delete in-window history; clean = last N own."""
    now = float(action.get("now") or time.time())
    count = int(action.get("count") or 10)
    window = float(action.get("window_hours") or 4) * 3600
    limit = max(count, 50) if clean else 200
    rows = adapter.history(_chat_ref(chat_id), limit=limit) or []
    picked = []
    for row in rows:
        mid = str(getattr(row, "message_id", "") or
                  (row.get("id") if isinstance(row, dict)
                   else "") or "")
        if not mid:
            continue
        ts = float(getattr(row, "ts", 0) or
                   (row.get("ts") if isinstance(row, dict)
                    else 0) or 0)
        if ts > 1e12:  # bridge ms epoch
            ts /= 1000.0
        meta = getattr(row, "meta", None) or {}
        own = bool(meta.get("own_message")) or \
            getattr(row, "incoming", True) is False
        if clean:
            if own:
                picked.append(mid)
        elif ts >= now - window:
            picked.append(mid)
    if clean:
        picked = picked[-count:]
    deleted = failed = 0
    errors = []
    for mid in picked:
        verdict = _verdict(adapter.admin_delete(
            _chat_ref(chat_id), mid))
        if verdict["ok"]:
            deleted += 1
        else:
            failed += 1
            errors.append(verdict.get("error") or mid)
    if failed and not deleted:
        return {"ok": False, "deleted": 0, "failed": failed,
                "error": "bridge refused deletes: "
                         + "; ".join(errors[:3])}
    return {"ok": True, "deleted": deleted, "failed": failed}


def normalize_bridge_event(event: Any) -> dict[str, Any] | None:
    """Raw bridge dict or adapter ChatMessage -> floor shape."""
    if isinstance(event, dict):
        return event
    chat = getattr(event, "chat", None)
    if chat is None:
        return None
    meta = getattr(event, "meta", None) or {}
    service = str(meta.get("service") or "")
    chat_id = str(getattr(chat, "chat_id", "") or "")
    sender = str(getattr(event, "sender_id", "") or "")
    if service == "call_offer":
        return {"type": "call_offer",
                "id": str(meta.get("call_id") or ""),
                "from": {"id": sender},
                "chat": {"id": chat_id}}
    if service == "status_post":
        return {"type": "status_post",
                "id": str(getattr(event, "message_id", "")
                          or ""),
                "from": {"id": sender},
                "chat": {"id": "status@broadcast"},
                "text": str(getattr(event, "text", "") or "")}
    return {"type": "message",
            "id": str(getattr(event, "message_id", "") or ""),
            "from": {"id": sender},
            "chat": {"id": chat_id,
                     "kind": str(getattr(chat, "kind", "")
                                 or "")},
            "text": str(getattr(event, "text", "") or "")}


def route_bridge_event(floor: Any, tenant: str, event: Any, *,
                       owner_stopped: Any = False,
                       brain_ok: Any = True,
                       now: float | None = None):
    """Live intake with the personal-surface gate composed.

    Owner stop / degraded brain -> observed only: no executor
    call, no queue row, reason named.  Otherwise the floor's
    anti handlers decide (None = ordinary, untouched)."""
    normalized = normalize_bridge_event(event)
    if normalized is None:
        return None
    if _gate(owner_stopped, "whatsapp"):
        return {"ok": True, "action": "observed",
                "reason": "owner stop standing — observe-only"}
    if not _gate(brain_ok):
        return {"ok": True, "action": "observed",
                "reason": "brain degraded — observe-only"}
    return floor.handle_bridge_event(tenant, normalized,
                                     now=now)


def bind_runtime_bridge(floor: Any, adapter: Any, *,
                        owner_stopped: Any = False,
                        brain_ok: Any = True) -> Callable:
    """Bind floor to the adapter; return the event router."""
    floor.bind_bridge(whatsapp_executor(
        adapter, owner_stopped=owner_stopped,
        brain_ok=brain_ok))

    def router(tenant: str, event: Any, *,
               now: float | None = None):
        return route_bridge_event(
            floor, tenant, event,
            owner_stopped=owner_stopped, brain_ok=brain_ok,
            now=now)

    return router
