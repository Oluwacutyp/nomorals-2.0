"""WhatsApp/Telegram UX tap host wiring (septorch cards).

The reachable door between the septorch UX envelope and the chat
gateway. ``ux_plan`` (septorch) registers card buttons server-side
by id and returns ordered sends (ack first, then card); this module
is the host consumer that actually puts those sends on the gateway
and routes the tap back:

* Outbound: :func:`send_ux_card` turns a septorch result (or its
  ``ux`` envelope) into a plan, sends the ack first, then the card
  text with gateway buttons ``[[(label, "septorch_tap uxb_...")]]``
  — the callback carries only the registered button id, never the
  payload. WhatsApp renders interactive/list/text per its own
  account policy; the Telegram bot adapter HMAC-signs the callback.
* Inbound: both surfaces re-enter a tap as a synthetic
  ``/septorch_tap uxb_...`` command message. :func:`handle_tap_message`
  claims exactly that shape (strict regex, nothing else), derives
  the actor from the gateway-stamped platform + sender id (never
  from message text), executes ``ux_tap_host`` (which revalidates
  actor/scope/expiry/integrity and writes exactly once), and sends
  the result card back through the same door.

Honesty: ``live`` is False everywhere here. A gateway send verdict
is the adapter's word, not a live WhatsApp/Telegram tap proof; that
walk is still owed on a real host. Typed ``/septorch_tap <id>`` is
treated identically to a tap — the actor revalidation inside
``ux_tap_host`` is the gate, so typing grants nothing a tap would
not. Webhook/service/bot senders never execute a tap: their sender
id is caller-asserted, not platform-authenticated.
"""

from __future__ import annotations

import json
import re
from typing import Any

__all__ = ["TAP_CALLBACK_PREFIX", "parse_tap_text",
           "surface_for_platform", "scope_for_kind",
           "actor_for", "send_ux_card", "handle_tap_message"]

TAP_CALLBACK_PREFIX = "septorch_tap "
_TAP_RE = re.compile(r"^/?septorch_tap (uxb_[0-9a-f]{16})$")

#: Only these platforms render card buttons and authenticate the
#: tapper; every other surface (webhook/sms/web/local/discord/…)
#: has a caller-asserted sender and must never execute a tap.
_TAP_PLATFORMS = {
    "telegram": "telegram", "telegram-bot": "telegram",
    "telegram-personal": "telegram", "whatsapp": "whatsapp"}
#: Shared/anonymous sender ids that are never a person.
_SHARED_SENDER_IDS = frozenset({"1087968824", "136817688"})


def parse_tap_text(text: Any) -> str | None:
    """The registered button id iff *text* is exactly a tap."""
    m = _TAP_RE.match(str(text or "").strip())
    return m.group(1) if m else None


def surface_for_platform(platform: Any) -> str:
    p = str(platform or "").strip().lower()
    if p.startswith("telegram"):
        return "telegram"
    if p.startswith("whatsapp"):
        return "whatsapp"
    return "plain"


def scope_for_kind(kind: Any) -> str:
    # Unknown kind fails closed to group (private detail withheld).
    return "dm" if str(kind or "").strip().lower() == "dm" \
        else "group"


def actor_for(platform: Any, sender_id: Any) -> str:
    """Host actor ``platform:sender``; '' when unprovable."""
    p = _TAP_PLATFORMS.get(str(platform or "").strip().lower(),
                           "")
    sender = str(sender_id or "").strip()
    # WhatsApp sender forms: phone JID / device-suffixed / bare.
    sender = sender.split("@", 1)[0].split(":", 1)[0].strip()
    if not p or not sender:
        return ""
    return f"{p}:{sender}"


def _plan_sends_to_gateway(plan: dict[str, Any]) -> list[dict]:
    """Translate ux_plan sends to gateway send() calls, in order."""
    calls = []
    for send in plan.get("sends") or []:
        if not isinstance(send, dict):
            continue
        if send.get("kind") == "ack":
            calls.append({"kind": "ack",
                          "text": str(send.get("text") or ""),
                          "buttons": None})
            continue
        payload = send.get("payload") or {}
        text, buttons = "", []
        interactive = payload.get("interactive")
        if isinstance(interactive, dict):
            text = str((interactive.get("body") or {})
                       .get("text") or "")
            for b in ((interactive.get("action") or {})
                      .get("buttons") or []):
                reply = (b or {}).get("reply") or {}
                if reply.get("id"):
                    buttons.append([(
                        str(reply.get("title") or "Open"),
                        TAP_CALLBACK_PREFIX + str(reply["id"]))])
        elif payload.get("method") == "sendMessage":
            text = str(payload.get("text") or "")
            rows = ((payload.get("reply_markup") or {})
                    .get("inline_keyboard") or [])
            for row in rows:
                for b in row or []:
                    if (b or {}).get("callback_data"):
                        buttons.append([(
                            str(b.get("text") or "Open"),
                            TAP_CALLBACK_PREFIX
                            + str(b["callback_data"]))])
        else:
            text = str(payload.get("text") or "")
        calls.append({"kind": "card", "text": text,
                      "buttons": buttons or None})
    return calls


def _norm_line(text: Any) -> str:
    """Dedupe key. Strips only a bullet prefix and paired
    markdown edges — never a bare sign/comparator/rank
    (-₦5,000, >5 slots, #1 item stay distinct)."""
    s = " ".join(str(text or "").split()).casefold()
    s = re.sub(r"^[•·*\-]\s+", "", s)
    for _m in ("**", "__", "`", "*"):
        if len(s) > 2 * len(_m) and s.startswith(_m) \
                and s.endswith(_m):
            s = s[len(_m):-len(_m)].strip()
            break
    return s


def proven_reply_lines(entries: Any, since_seq: int,
                       chat_key: str) -> list[str]:
    """Lines from outbound sends proven delivered (verdict ok,
    not queued/delivery-unknown) to this chat after since_seq.
    Entries are (seq, chat_key, text, proven) tuples recorded
    by the gateway at its outbound-verdict funnel. Anything
    unproven contributes nothing — dedupe fails safe to the
    full card."""
    out: list[str] = []
    if not isinstance(entries, (list, tuple)):
        return out
    for e in entries:
        try:
            seq, key, text, proven = e
        except (TypeError, ValueError):
            continue
        if proven is not True or int(seq) <= int(since_seq) \
                or str(key) != str(chat_key):
            continue
        out.extend(_ln[:500] for _ln in
                   str(text or "").splitlines() if _ln.strip())
    return out[:200]


def send_ux_card(gateway: Any, platform: str, chat: Any,
                 result: dict[str, Any], *, actor: str,
                 scope: str | None = None,
                 store_path: str = "",
                 already_sent_lines: Any = None) -> dict[str, Any]:
    """Send a septorch result card through the gateway, ack first.

    ``actor`` is the host actor the card is for (``platform:sender``
    or a linked legacy name); buttons bind to it server-side. The
    receipt names every send verdict; a failed ack never blocks
    the material card, a failed card makes the receipt not-ok.
    """
    from ...tools.septorch import septorch, ux_card, \
        ux_host_plan

    surface = surface_for_platform(platform)
    if scope is None:
        scope = scope_for_kind(getattr(chat, "kind", ""))
    if not isinstance(result, dict) or not result.get("action"):
        # A bare envelope's lines cannot be verified against this
        # host scope/surface/actor (DM lines reused in a group
        # would leak) — refuse by name, send nothing.
        return {"ok": False, "action": "send_ux_card",
                "error_kind": "bad_input",
                "error": "result must be a septorch result; "
                         "bare ux envelopes are not trusted",
                "live": False, "real_money": False}
    # Rebuild the card for THIS surface/scope/actor: group scope
    # redacts private actions by default-deny in ux_card.
    _settings = result.get("settings") if isinstance(
        result.get("settings"), dict) else None
    if _settings is None and actor:
        try:
            _settings = septorch(
                "settings", player=actor, actor=actor,
                store_path=store_path).get("settings")
        except Exception:
            _settings = None
    envelope = ux_card(result, surface=surface, actor=actor,
                       scope=scope, settings=_settings)
    # Duplicate text+card: the producer path already delivered
    # the brain's text reply before this card. Lines the reply
    # already carried (exact normalized match) are dropped
    # from the card body, and the stale "Working on it" ack —
    # work is done, text is out — is suppressed. Dedupe only
    # ever removes lines from the scope-safe rebuilt envelope;
    # it never adds content. Paraphrased duplicates are not
    # detected (named, not faked).
    _deduped = 0
    _ack_suppressed = False
    from collections import Counter as _Counter
    _sent_keys: Any = _Counter()
    if isinstance(already_sent_lines, (list, tuple)):
        for _ln in list(already_sent_lines)[:200]:
            if isinstance(_ln, str):
                _k = _norm_line(_ln[:500])
                if _k:
                    _sent_keys[_k] += 1
    if _sent_keys and isinstance(envelope, dict):
        _lines = [str(x) for x in envelope.get("lines") or []]
        _kept = []
        for _x in _lines:
            _k = _norm_line(_x)
            if _sent_keys.get(_k):
                _sent_keys[_k] -= 1
            else:
                _kept.append(_x)
        _deduped = len(_lines) - len(_kept)
        _fb = envelope.get("feedback")
        if isinstance(_fb, dict) and _fb.get(
                "host_must_send_ack_first"):
            envelope["feedback"] = {
                **_fb, "ack_text": "",
                "host_must_send_ack_first": False}
            _ack_suppressed = True
        _quote = envelope.get("quote_context") or {}
        _shown_quote = isinstance(_quote, dict) and \
            _quote.get("state") == "shown" and _quote.get("text")
        if _deduped and not _kept:
            if not (envelope.get("buttons") or []) and not \
                    envelope.get("numbered_fallback") and not \
                    _shown_quote:
                # Pure duplicate, nothing tappable: send
                # nothing, register nothing.
                return {"ok": True, "action": "send_ux_card",
                        "surface": surface, "scope": scope,
                        "sends": [], "deduped_lines": _deduped,
                        "ack_suppressed": _ack_suppressed,
                        "card_skipped": "duplicate_of_reply",
                        "live": False, "real_money": False,
                        "note": "card duplicated the text "
                                "reply and carried no "
                                "buttons — skipped by name"}
            # Buttons still need a body: title line only —
            # but only when shown buttons will actually
            # render (surface cap, no WhatsApp truncated-
            # title collision, non-empty title). Otherwise
            # keep the full body + numbered labels so the
            # actions survive as text.
            _btns = envelope.get("buttons") or []
            _cap = {"whatsapp": 3, "telegram": 8}.get(
                surface, 0)
            _titles = [(str(b.get("label") or "Open")[:19]
                        + "…" if len(str(
                            b.get("label") or "Open")) > 20
                        else str(b.get("label") or "Open"))
                       for b in _btns[:_cap]]
            _renders = bool(_cap and _btns
                            and _lines and _lines[0].strip()
                            and not (surface == "whatsapp"
                                     and len(set(_titles))
                                     != len(_titles)))
            if _renders:
                _kept = _lines[:1]
            else:
                _kept = list(_lines) + [
                    f"{i + 1}. {b.get('label', '')}"
                    for i, b in enumerate(_btns)]
                _deduped = 0
        if _deduped:
            envelope["lines"] = _kept
            envelope["title"] = _kept[0] if _kept else "" 
    # Host door, not the model-callable septorch action:
    # only this path receives activation_token.
    plan = ux_host_plan(actor, actor, json.dumps(envelope),
                        surface, scope, store_path,
                        chat_key=str(getattr(chat, "key", "")
                                     or ""))
    if not plan.get("ok"):
        # Definite refusal: material must not vanish. Plain-
        # send the card lines + numbered labels (no buttons
        # were registered/shown, so text is the only surface).
        _fb_lines = [str(x) for x in
                     envelope.get("lines") or []]
        _fb_lines += [f"{i + 1}. {b.get('label', '')}"
                      for i, b in enumerate(
                          envelope.get("buttons") or [])]
        _fb_ok = False
        if _fb_lines:
            _v = gateway.send(platform, chat,
                              "\n".join(_fb_lines),
                              buttons=None)
            _fb_ok = bool(getattr(_v, "ok", False))
        return {"ok": False, "action": "send_ux_card",
                "plan": plan, "sends": [],
                "fallback_sent": _fb_ok,
                "deduped_lines": _deduped,
                "ack_suppressed": _ack_suppressed,
                "live": False, "real_money": False,
                "note": "plan refused — plain fallback "
                        + ("sent" if _fb_ok else "failed")}
    sends = []
    card_ok = False
    ack_ok = True
    _card_attempted = False
    _card_held = False
    for call in _plan_sends_to_gateway(plan):
        if not call["text"].strip() and not call["buttons"]:
            sends.append({**call, "ok": False,
                          "error": "empty send skipped by name"})
            continue
        if call["kind"] == "card":
            _card_attempted = True
        verdict = gateway.send(platform, chat, call["text"],
                               buttons=call["buttons"])
        if call["kind"] == "card" and (
                getattr(verdict, "queued", False)
                or getattr(verdict, "delivery_unknown", False)):
            # Queued/unknown: card may still land. Hold pending
            # — neither activate nor deactivate (breaker P1-7).
            _card_held = True
        ok = bool(getattr(verdict, "ok", False))
        sends.append({
            "kind": call["kind"], "ok": ok,
            "buttons": len(call["buttons"] or []),
            "message_id": str(getattr(verdict, "message_id", "")
                              or ""),
            "error": str(getattr(verdict, "error", "") or "")})
        if call["kind"] == "card":
            card_ok = ok
        if call["kind"] == "ack":
            ack_ok = ok
    # Phase two: buttons were registered pending. Activate
    # exactly the shown ids iff the card send verdict is ok;
    # any card failure deactivates every registered id so an
    # undelivered card can never be tapped by typed id.
    _activation = None
    _token = str(plan.get("activation_token") or "")
    if not _token and (plan.get("shown_button_ids")
                       or plan.get("button_ids")):
        # Shown buttons but no host token: receipt must not
        # read ok with untappable buttons (breaker).
        _activation = {"ok": False, "action": "ux_activate",
                       "error": "activation token missing - "
                                "buttons untappable"}
    elif _card_held:
        _activation = {"ok": False, "action": "ux_activate",
                       "state": "held_pending",
                       "note": "card queued/delivery-unknown - "
                               "buttons held pending, neither "
                               "armed nor killed"}
    elif _token:
        _door = "ux_activate" if card_ok else "ux_deactivate"
        _ids = (plan.get("shown_button_ids") if card_ok
                else plan.get("button_ids")) or []
        if _ids:
            try:
                from ...tools.septorch import ux_activation
                _activation = ux_activation(
                    actor, actor,
                    query=json.dumps(
                        {"token": _token, "button_ids": _ids}),
                    store_path=store_path,
                    chat_key=str(getattr(chat, "key", "")
                                 or ""),
                    activate=card_ok)
            except Exception as exc:  # noqa: BLE001 - named
                _activation = {"ok": False, "action": _door,
                               "error": str(exc)}
        elif card_ok:
            # Plain surface: no buttons shown, nothing to
            # activate; pending ids stay untappable by design.
            _activation = {"ok": True, "action": "ux_activate",
                           "flipped": [], "refused": [],
                           "note": "no buttons shown on this "
                                   "surface — pending ids stay "
                                   "untappable"}
    _fallback_sent = False
    if _card_attempted and not card_ok and not _card_held:
        # Definite card failure (not queued/unknown): plain-
        # send kept lines + numbered labels so non-duplicate
        # material and actions survive as text.
        _fb_lines = [str(x) for x in
                     envelope.get("lines") or []]
        _fb_lines += [f"{i + 1}. {b.get('label', '')}"
                      for i, b in enumerate(
                          envelope.get("buttons") or [])]
        if _fb_lines:
            _v = gateway.send(platform, chat,
                              "\n".join(_fb_lines),
                              buttons=None)
            _fallback_sent = bool(getattr(_v, "ok", False))
            sends.append({"kind": "fallback",
                          "ok": _fallback_sent, "buttons": 0,
                          "message_id": str(getattr(
                              _v, "message_id", "") or ""),
                          "error": str(getattr(
                              _v, "error", "") or "")})
    return {"ok": bool(card_ok and ack_ok
                       and (_activation is None
                            or _activation.get("ok"))),
            "activation": _activation,
            "ack_ok": ack_ok, "card_ok": card_ok,
            "degraded": bool(card_ok and not ack_ok),
            "action": "send_ux_card",
            "surface": surface, "scope": scope,
            "buttons_registered": plan.get("buttons_registered"),
            "buttons_shown": plan.get("buttons_shown"),
            "overflow_named": plan.get("overflow_named"),
            "warnings": plan.get("warnings"),
            "silent_drops": plan.get("silent_drops", 0),
            "sends": sends, "deduped_lines": _deduped,
            "fallback_sent": _fallback_sent,
            "ack_suppressed": _ack_suppressed,
            "live": False, "real_money": False,
            "note": "gateway verdicts only — live WhatsApp/"
                    "Telegram tap walk still owed"}


def handle_tap_message(gateway: Any, message: Any, *,
                       store_path: str = "") -> dict[str, Any] | None:
    """Execute one inbound tap; None when the text is not a tap.

    The gateway calls this after its intake filters (owner stamp,
    identity, rate limit) and before the brain handler, so a tap
    never spends a brain turn and never bypasses intake. Actor and
    scope come from the message's platform/sender/chat kind only.
    """
    bid = parse_tap_text(getattr(message, "text", ""))
    if bid is None:
        return None
    chat = message.chat
    platform = str(getattr(chat, "platform", "") or "")
    meta = getattr(message, "meta", None) or {}
    base = {"ok": False, "action": "ux_tap_host",
            "button_id": bid, "handled": True, "live": False,
            "real_money": False}
    if platform.strip().lower() not in _TAP_PLATFORMS \
            or getattr(message, "incoming", True) is not True \
            or meta.get("service") or meta.get("stale_replay") \
            or meta.get("sender_is_bot") is True \
            or str(getattr(message, "sender_id", "") or ""
                   ).strip() in _SHARED_SENDER_IDS:
        # Caller-asserted sender: execute nothing, send nothing
        # (no outbound surface for a forged tap).
        return {**base, "state": "refused",
                "error_kind": "unauthenticated_surface",
                "error": "tap sender is not platform-"
                         "authenticated — nothing executed"}
    actor = actor_for(platform, getattr(message, "sender_id", ""))
    scope = scope_for_kind(getattr(chat, "kind", ""))
    if not actor:
        gateway.send(platform, chat,
                     "That button needs a known sender — "
                     "tap a fresh card, nothing charged.")
        return {**base, "state": "refused",
                "error_kind": "unknown_sender",
                "error": "tap without sender id refused"}
    from ...tools.septorch import septorch

    out = septorch("ux_tap_host", player=actor, actor=actor,
                   query=bid, scope=scope, store_path=store_path,
                   chat_key=str(getattr(chat, "key", "") or ""))
    receipt = {**base, "ok": bool(out.get("ok")),
               "state": out.get("state"),
               "executed": bool(out.get("executed")),
               "error_kind": out.get("error_kind")}
    result = out.get("result") if isinstance(
        out.get("result"), dict) else None
    if out.get("state") == "in_progress":
        # First tap may be charging right now: never say
        # nothing charged / tap a fresh card.
        gateway.send(platform, chat,
                     "⏳ Already working on that tap — "
                     "wait for the result, no need to "
                     "tap again.")
        receipt["sent"] = "in_progress"
    elif out.get("state") == "dm_only":
        gateway.send(platform, chat, str(
            out.get("note") or "Private — check your DM."))
        receipt["sent"] = "dm_pointer"
    elif out.get("state") == "expired" and isinstance(
            out.get("fresh"), dict):
        gateway.send(platform, chat, str(
            out.get("note") or "That card expired."))
        receipt["card"] = send_ux_card(
            gateway, platform, chat, out["fresh"], actor=actor,
            scope=scope, store_path=store_path)
        receipt["sent"] = "expired_plus_fresh"
    elif result is not None:
        receipt["card"] = send_ux_card(
            gateway, platform, chat, result, actor=actor,
            scope=scope, store_path=store_path)
        receipt["sent"] = "result_card"
    else:
        gateway.send(platform, chat, "❌ " + (
            "that button did not work"
            if scope == "group" else str(
                out.get("error")
                or "that button did not work"))
            + "\n↪ Tap a fresh card — nothing charged.")
        receipt["sent"] = "error_text"
    return receipt
