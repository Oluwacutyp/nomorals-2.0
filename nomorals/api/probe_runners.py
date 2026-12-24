"""Real deployment probe runners: sparks / buttons / start-bot.

Wave 32.  Wave 31 shipped the endpoints
(:mod:`nomorals.api.probe_routes`) with injected runner seams and
named the remaining debt: no real runner was wired, so every probe
answered 503 ``runner_not_wired``.  This module is that wiring —
adapters over the machinery that already exists, nothing parallel:

* **Sparks** runs ONE real economy-claim pass
  (``run_economy_claim_tick_once``) scoped by ``only_groups`` to
  the one designated test group, through the live gateway, and
  counts what actually went out by wrapping the tick's sender:
  aggregate summaries to the group, personal cards, own-account
  bulk DMs, duplicates, a phone-shaped string in any sent text,
  the Start-bot deep-link button, and the tick's pending queue
  count.  The shared notification ledger below the tick is the
  durable exactly-once; the endpoint's probe-event dedupe is the
  replay guard above it.
* **Buttons** registers one bound interactive card per requested
  kind (``social.chat.interactive`` registry, member-scoped,
  single-use, ``ix:`` wire ids), sends each through the gateway
  with its authored form (``buttons_form=quick|list`` — wave 32
  seam, so the account form policy cannot silently turn the list
  card into a quick-reply card or vice versa), reads the render
  verdict off each ``SendResult.buttons_form`` (interactive/list
  is native, text is the numbered fallback, unknown is unknown),
  then waits for Stephanie's tap on the gateway's inbound
  observer funnel and dispatches it through ``dispatch_tap``
  synchronously in the observer — before the runtime's arena hook
  sees it, so the runtime replays the receipt as duplicate and
  replies nothing.  A deliberate re-dispatch of the same tap
  message id must replay as duplicate; that is the
  exactly-once evidence, counted, never assumed.
* **Start-bot** arms the same observer funnel for the configured
  member's ``/start`` on a bot surface, snapshots the pending
  queue *before* the gateway's claim-before-deliver pass runs
  (the observer placement guarantees the order), then watches
  the ledger drain and the outbound funnel for the menu send.
  There is no bypass leg in this runner — ``bypass_attempted``
  is False because the code path that could attempt one does
  not exist here (wave 30 research: no legitimate bypass).

Deployment config (env, read once at build; restart to change —
the gateway/surface/ledger themselves resolve per call, so
adapter pairing may attach after the API starts).  A probe whose
config is absent gets NO runner and the endpoint stays an honest
503; config present but no live gateway at call time acks an
executed-failed shape (nothing sent, counts zero) rather than
inventing a pass:

* ``NM_PROBE_SPARKS_GROUP`` — test group key
  (``whatsapp:<jid>@g.us`` / ``telegram-bot:<id>`` / ...).
* ``NM_PROBE_BUTTONS_CHAT`` — WhatsApp chat key or bare JID the
  cards go to (self-chat or the test group).
* ``NM_PROBE_BUTTONS_MEMBER`` — sender id allowed to tap
  (default: the chat id part; set it in a group).
* ``NM_PROBE_START_DM_ID`` — the member's Telegram user id whose
  ``/start`` is awaited.
* ``NM_PROBE_START_PLATFORM`` — bot surface to await it on
  (default ``telegram-bot``; any bot surface matches when the
  configured one is a family prefix — see code).
* ``NM_PUBLIC_BOT_USERNAME`` / ``NM_NOTIFICATION_LEDGER_PATH``
  — the wave-29/30 config the tick and gateway already read.

Counts/flags only leave this module, exactly like the endpoint
contract: no member identity, card body, or phone number is
returned, logged, or stored by a runner.  Nothing here sends
traffic by being built or registered — a runner sends only when
its authenticated endpoint is called.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ProbeRunnerConfig",
    "ProbeRunners",
    "build_probe_runners",
    "probe_runner_config",
]

#: Env names that configure each runner (deployment config docs
#: and the wiring report share this one table).
CONFIG_ENV: dict[str, tuple[str, ...]] = {
    "sparks": ("NM_PROBE_SPARKS_GROUP",),
    "buttons": ("NM_PROBE_BUTTONS_CHAT",),
    "start-bot": ("NM_PROBE_START_DM_ID",),
}


@dataclass(frozen=True)
class ProbeRunnerConfig:
    """Deployment probe targets, from env only.  Values are
    operator-configured destinations, never request input: the
    endpoint body cannot name a group, chat, or member."""

    sparks_group: str = ""
    buttons_chat: str = ""
    buttons_member: str = ""
    start_dm_id: str = ""
    start_platform: str = "telegram-bot"
    public_bot_username: str = ""

    def missing(self, probe: str) -> list[str]:
        """Env names still needed before ``probe`` can run."""
        values = {
            "sparks": (self.sparks_group,),
            "buttons": (self.buttons_chat,),
            "start-bot": (self.start_dm_id,),
        }[probe]
        return [name for name, value
                in zip(CONFIG_ENV[probe], values, strict=True)
                if not value]


def probe_runner_config(
        env: Mapping[str, str] | None = None) -> ProbeRunnerConfig:
    environ = os.environ if env is None else env

    def _get(name: str) -> str:
        return str(environ.get(name, "") or "").strip()

    return ProbeRunnerConfig(
        sparks_group=_get("NM_PROBE_SPARKS_GROUP"),
        buttons_chat=_get("NM_PROBE_BUTTONS_CHAT"),
        buttons_member=_get("NM_PROBE_BUTTONS_MEMBER"),
        start_dm_id=_get("NM_PROBE_START_DM_ID"),
        start_platform=(_get("NM_PROBE_START_PLATFORM")
                        or "telegram-bot"),
        public_bot_username=(
            _get("NM_PUBLIC_BOT_USERNAME")
            or _get("NM_TG_BOT_USERNAME")).lstrip("@"),
    )


@dataclass
class ProbeRunners:
    """The three runners (None = unconfigured, endpoint 503s)
    plus a secret-free wiring report: booleans and env names
    only, never a configured destination."""

    sparks: Callable[..., Any] | None = None
    buttons: Callable[..., Any] | None = None
    start_bot: Callable[..., Any] | None = None
    wiring: dict[str, Any] = field(default_factory=dict)


def _resolve_gateway(context: Any, injected: Any) -> Any:
    if injected is not None:
        return injected
    try:
        from ..agents.notifier import resolve_gateway

        return resolve_gateway(context)
    except Exception:  # noqa: BLE001 - no gateway: honest zeros
        return None


def _resolve_surface(context: Any, injected: Any,
                     cache: dict[str, Any]) -> Any:
    if injected is not None:
        return injected
    if cache.get("surface") is not None:
        return cache["surface"]
    surface = getattr(context, "group_surface", None)
    if surface is None:
        runtime = getattr(context, "partner_runtime", None) \
            or getattr(context, "runtime", None)
        getter = getattr(runtime, "_group_surface", None)
        if callable(getter):
            try:
                surface = getter()
            except Exception:  # noqa: BLE001
                surface = None
    if surface is None:
        try:
            from ..social.chat.group_surface import default_surface

            ws = getattr(getattr(context, "settings", None),
                         "workspace_dir", ".") or "."
            surface = default_surface(ws)
        except Exception:  # noqa: BLE001
            surface = None
    cache["surface"] = surface
    return surface


def _resolve_ledger(context: Any, injected: Any, gateway: Any,
                    surface: Any) -> Any:
    if injected is not None:
        return injected
    ledger = getattr(gateway, "notification_ledger", None)
    if ledger is not None:
        return ledger
    try:
        from ..community.economy_jobs import _resolve_ledger as _r

        return _r(None, surface, context)
    except Exception:  # noqa: BLE001
        return None


def _send_ok(result: Any) -> bool:
    if isinstance(result, bool):
        return result
    return bool(getattr(result, "ok", False))


# ── sparks ────────────────────────────────────────────────────────


def _sparks_runner(context: Any, config: ProbeRunnerConfig, *,
                   gateway: Any, surface: Any, ledger: Any,
                   tick: Callable[..., Any] | None,
                   cache: dict[str, Any]) -> Callable[..., Any]:
    def run(probe_event_id: str, timeout_s: float) -> dict[str, Any]:
        # timeout_s bounds tap/start waits; the sparks pass is
        # synchronous and bounded by the group's dm_max_per_pass
        # cap + tick election, so there is no wait to bound here.
        del probe_event_id, timeout_s
        zero = {"triggered": False, "aggregate_summaries": 0,
                "duplicates": 0, "own_account_bulk_dm": 0,
                "phone_exposed": False, "pending_queued": 0,
                "start_bot_button": False,
                "personal_cards_sent": 0}
        gw = _resolve_gateway(context, gateway)
        surf = _resolve_surface(context, surface, cache)
        if gw is None or surf is None:
            return zero
        group_key = config.sparks_group
        platform = group_key.partition(":")[0]
        sent: list[dict[str, Any]] = []

        def _send(plat: str, chat: Any, text: str, *,
                  buttons: Any = None, parse_mode: str = "",
                  **kw: Any) -> Any:
            result = gw.send(plat, chat, text, buttons=buttons,
                             parse_mode=parse_mode, **kw)
            sent.append({
                "platform": str(plat or ""),
                "kind": str(getattr(chat, "kind", "") or ""),
                "chat_id": str(getattr(chat, "chat_id", "")
                               or ""),
                "text": str(text or ""),
                "buttons": buttons,
                "ok": _send_ok(result),
            })
            return result

        adapters = getattr(gw, "adapters", None)
        adapters = dict(adapters) if isinstance(adapters, dict) \
            else None
        if adapters is not None and platform not in adapters:
            # The tick skips groups whose platform has no adapter
            # in the map; passing None lets the send itself fail
            # honestly instead of the group silently not running.
            adapters = None
        run_tick = tick
        if run_tick is None:
            from ..community.economy_jobs import run_economy_claim_tick_once

            run_tick = run_economy_claim_tick_once
        summary = run_tick(
            context=context, surface=surf, send=_send,
            adapters=adapters,
            notification_ledger=_resolve_ledger(
                context, ledger, gw, surf),
            only_groups={group_key})
        from ..social.chat.notification_ledger import is_own_account_surface, redact_phones

        group_chat_id = group_key.partition(":")[2]
        summaries = [s for s in sent if s["ok"]
                     and s["kind"] == "group"
                     and s["chat_id"] == group_chat_id]
        personal = [s for s in sent if s["ok"]
                    and s["kind"] == "dm"]
        bulk = [s for s in personal
                if is_own_account_surface(s["platform"])]
        per_chat: dict[str, int] = {}
        for s in personal:
            per_chat[s["chat_id"]] = per_chat.get(s["chat_id"], 0) + 1
        duplicates = max(0, len(summaries) - 1) + sum(
            n - 1 for n in per_chat.values() if n > 1)
        phone_exposed = any(
            redact_phones(s["text"]) != s["text"] for s in sent)
        start_button = False
        for s in summaries:
            if "?start=sparks" in s["text"]:
                start_button = True
            for row in s["buttons"] or []:
                for button in row or []:
                    action = str(button[1]) if len(button) > 1 \
                        else ""
                    if action.startswith("https://t.me/") \
                            and "?start=sparks" in action:
                        start_button = True
        return {
            "triggered": int(summary.get("groups") or 0) >= 1,
            "aggregate_summaries": len(summaries),
            "duplicates": duplicates,
            "own_account_bulk_dm": len(bulk),
            "phone_exposed": phone_exposed,
            "pending_queued": int(summary.get("dm_pending") or 0),
            "start_bot_button": start_button,
            "personal_cards_sent": len(personal),
        }

    return run


# ── buttons ───────────────────────────────────────────────────────

_BUTTON_FORM = {"quick_reply": "quick", "list": "list"}
_NATIVE_FORMS = ("interactive", "list")


def _buttons_runner(context: Any, config: ProbeRunnerConfig, *,
                    gateway: Any, registry: Any,
                    poll_s: float) -> Callable[..., Any]:
    def run(kinds: tuple[str, ...],
            timeout_s: float) -> dict[str, Any]:
        from ..social.chat import interactive as ix
        from ..social.chat.base import ChatKind, ChatRef

        zero = {"sent": False, "render": "none", "route": "",
                "tap_received": False, "dispatched_once": False,
                "duplicate_dispatches": 0}
        gw = _resolve_gateway(context, gateway)
        if gw is None:
            return zero
        raw_chat = config.buttons_chat
        if ":" in raw_chat and not raw_chat.split(":", 1)[0].isdigit():
            platform, _, chat_id = raw_chat.partition(":")
        else:
            platform, chat_id = "whatsapp", raw_chat
        if not platform.startswith("whatsapp") or not chat_id:
            return zero
        kind = (ChatKind.GROUP if chat_id.endswith("@g.us")
                else ChatKind.DM)
        chat = ChatRef(platform=platform, chat_id=chat_id,
                       kind=kind)
        member = config.buttons_member or chat_id
        reg = registry if registry is not None else ix.REGISTRY

        cards: dict[str, Any] = {}   # token -> {kind, bound}
        for button_kind in kinds:
            if button_kind not in _BUTTON_FORM:
                continue
            body = (f"Devon buttons probe ({button_kind}): "
                    "tap a button to prove native rendering.")
            if button_kind == "list":
                spec = ix.list_message(body, [{
                    "title": "Probe",
                    "rows": [{"id": "probe_list",
                              "label": "Tap me (list)",
                              "command": "probe_buttons"}]}],
                    title="Buttons probe")
            else:
                spec = ix.quick_reply_message(body, [ix.Action(
                    id="probe_quick", label="Tap me",
                    command="probe_buttons")])
            bound = reg.register(
                spec, tenant=chat.key, room=chat.key,
                member=member, scope="member",
                platform=platform,
                ttl_s=max(float(timeout_s), 30.0) + 30.0,
                single_use=True)
            cards[bound.token] = {"kind": button_kind,
                                  "bound": bound}
        if not cards:
            return zero

        tap_state: dict[str, Any] = {}
        tap_event = threading.Event()
        handler_calls: list[str] = []

        def _handler(command, args, params, tap_ctx):
            handler_calls.append(str(command or ""))
            return {"probe": True}

        def _observer(message: Any) -> None:
            # Synchronous in the gateway funnel, before the
            # runtime handler: claim + dispatch our own bound tap
            # here; the runtime then replays the receipt as a
            # duplicate and answers nothing.
            text = str(getattr(message, "text", "") or "").strip()
            bare = text.lstrip("/")
            if not bare.startswith("ix:"):
                return
            parts = bare.split(":")
            if len(parts) != 3 or parts[1] not in cards:
                return
            if tap_event.is_set():
                return
            msg_chat = getattr(message, "chat", None)
            result = ix.dispatch_tap(
                text,
                ix.TapContext(
                    tenant=chat.key, room=chat.key,
                    member=str(getattr(message, "sender_id", "")
                               or member),
                    message_id=str(
                        getattr(message, "message_id", "") or ""),
                    platform=str(getattr(msg_chat, "platform", "")
                                 or platform)),
                _handler, registry=reg)
            tap_state.update({
                "token": parts[1], "text": text,
                "message_id": str(
                    getattr(message, "message_id", "") or ""),
                "sender_id": str(
                    getattr(message, "sender_id", "") or ""),
                "status": result.status, "ok": result.ok,
            })
            tap_event.set()

        unsubscribe = gw.add_inbound_observer(_observer)
        forms: dict[str, str] = {}
        sent_ok: dict[str, bool] = {}
        try:
            for card in cards.values():
                bound = card["bound"]
                rows = ix.bridge_buttons(bound)["buttons"]
                result = gw.send(
                    platform, chat, bound.spec.body,
                    buttons=[[(str(label), str(data))
                              for label, data in row]
                             for row in rows],
                    buttons_form=_BUTTON_FORM[card["kind"]],
                    durable=False)
                sent_ok[card["kind"]] = _send_ok(result)
                forms[card["kind"]] = str(
                    getattr(result, "buttons_form", "") or "")
                message_id = str(
                    getattr(result, "message_id", "") or "")
                if message_id:
                    reg.mark_sent(bound.token, message_id)
            deadline = time.monotonic() + max(float(timeout_s), 0.0)
            while not tap_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                tap_event.wait(min(poll_s, remaining))
        finally:
            unsubscribe()

        sent = bool(sent_ok) and all(sent_ok.values())
        if forms and all(f in _NATIVE_FORMS
                         for f in forms.values()):
            render = "native"
        elif any(f == "text" for f in forms.values()):
            render = "numbered"
        elif sent:
            render = "unknown"
        else:
            render = "none"
        route = ""
        adapters = getattr(gw, "adapters", None)
        adapter = (adapters.get(platform)
                   if isinstance(adapters, dict) else None)
        if adapter is not None:
            try:
                from ..social.chat.transport_seams import wa_route_for_adapter

                route = wa_route_for_adapter(adapter).removeprefix(
                    "wa-")
            except Exception:  # noqa: BLE001 - unknown route
                route = ""
        ack: dict[str, Any] = {
            "sent": sent, "render": render, "route": route,
            "tap_received": bool(tap_state),
            "dispatched_once": False, "duplicate_dispatches": 0,
        }
        if tap_state:
            ack["kind_tapped"] = cards[tap_state["token"]]["kind"]
            # Exactly-once evidence: re-dispatch the identical
            # tap message id; it must replay as duplicate and
            # never re-run the handler.
            again = ix.dispatch_tap(
                tap_state["text"],
                ix.TapContext(
                    tenant=chat.key, room=chat.key,
                    member=tap_state["sender_id"] or member,
                    message_id=tap_state["message_id"],
                    platform=platform),
                _handler, registry=reg)
            receipt = reg.receipt(
                chat.key, chat.key, tap_state["message_id"]) or {}
            ack["dispatched_once"] = bool(
                tap_state["status"] in ("dispatched", "duplicate")
                and receipt.get("status") == "dispatched"
                and len(handler_calls) <= 1)
            ack["duplicate_dispatches"] = max(
                0, len(handler_calls) - 1) + (
                    1 if again.status == "dispatched" else 0)
        return ack

    return run


# ── start-bot ─────────────────────────────────────────────────────


def _start_bot_runner(context: Any, config: ProbeRunnerConfig, *,
                      gateway: Any, surface: Any, ledger: Any,
                      cache: dict[str, Any],
                      poll_s: float) -> Callable[..., Any]:
    def run(phase: str, timeout_s: float) -> dict[str, Any]:
        del phase  # both phases await one real /start; the
        # endpoint state machine owns phase ordering/expectations
        zero = {"bypass_attempted": False,
                "start_received": False,
                "deep_link_valid": False,
                "pending_delivered": 0,
                "menu_dispatched": False}
        gw = _resolve_gateway(context, gateway)
        if gw is None:
            return zero
        surf = _resolve_surface(context, surface, cache)
        led = _resolve_ledger(context, ledger, gw, surf)
        dm_id = config.start_dm_id
        state: dict[str, Any] = {}
        start_event = threading.Event()
        outbound: list[dict[str, Any]] = []

        def _pending_count() -> int:
            if led is None:
                return 0
            try:
                return len(led.pending_for(dm_id=dm_id))
            except Exception:  # noqa: BLE001
                return 0

        def _inbound(message: Any) -> None:
            if start_event.is_set():
                return
            chat = getattr(message, "chat", None)
            platform = str(getattr(chat, "platform", "") or "")
            from ..social.chat.notification_ledger import is_bot_surface

            if not is_bot_surface(platform):
                return
            if config.start_platform and not (
                    platform == config.start_platform
                    or platform.startswith(
                        config.start_platform.rstrip("-"))):
                return
            if str(getattr(chat, "kind", "") or "") != "dm":
                return
            sender = str(getattr(message, "sender_id", "") or "")
            chat_id = str(getattr(chat, "chat_id", "") or "")
            if dm_id not in (sender, chat_id):
                return
            text = str(getattr(message, "text", "") or "").strip()
            if not text.startswith("/start"):
                return
            payload = text[len("/start"):].strip()
            # Snapshot BEFORE the gateway's pending delivery
            # (observer placement guarantees this order).
            state["pending_before"] = _pending_count()
            state["payload"] = payload
            start_event.set()

        def _outbound(platform: str, chat: Any, text: str, *,
                      buttons: Any = None, result: Any = None,
                      system_notification: bool = False,
                      notification_class: str = "") -> None:
            if str(getattr(chat, "chat_id", "") or "") != dm_id:
                return
            outbound.append({
                "ok": _send_ok(result),
                "system": bool(system_notification),
                "class": str(notification_class or ""),
            })

        unsub_in = gw.add_inbound_observer(_inbound)
        unsub_out = gw.add_outbound_observer(_outbound)
        try:
            deadline = time.monotonic() + max(float(timeout_s), 0.0)
            while not start_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                start_event.wait(min(poll_s, remaining))
            if not start_event.is_set():
                return zero
            # Delivery + menu ride the same inbound turn; poll
            # inside the same budget until both settle.
            while time.monotonic() < deadline:
                menu = any(o["ok"] and not o["system"]
                           for o in outbound)
                pending_after = _pending_count()
                delivered = max(
                    0, int(state.get("pending_before") or 0)
                    - pending_after)
                if menu and (delivered > 0
                             or int(state.get("pending_before")
                                    or 0) == 0):
                    break
                time.sleep(poll_s)
        finally:
            unsub_in()
            unsub_out()
        payload = str(state.get("payload") or "")
        deep_link_valid = bool(
            config.public_bot_username
            and (payload == "sparks"
                 or payload.startswith("sparks_")))
        pending_after = _pending_count()
        delivered = max(0, int(state.get("pending_before") or 0)
                        - pending_after)
        return {
            "bypass_attempted": False,
            "start_received": True,
            "deep_link_valid": deep_link_valid,
            "pending_delivered": delivered,
            "menu_dispatched": any(
                o["ok"] and not o["system"] for o in outbound),
        }

    return run


# ── builder ───────────────────────────────────────────────────────


def build_probe_runners(
        context: Any, *,
        env: Mapping[str, str] | None = None,
        gateway: Any = None, surface: Any = None,
        ledger: Any = None,
        tick: Callable[..., Any] | None = None,
        registry: Any = None,
        poll_s: float = 0.05) -> ProbeRunners:
    """Build the configured runners for ``context``.

    Injectable seams (``gateway`` / ``surface`` / ``ledger`` /
    ``tick`` / ``registry``) are for fake-transport tests; the
    deployment path passes none and every runner resolves the
    live gateway/surface/ledger per call.  Building sends
    nothing and reads no credential.
    """
    config = probe_runner_config(env)
    cache: dict[str, Any] = {}
    runners = ProbeRunners()
    if not config.missing("sparks"):
        runners.sparks = _sparks_runner(
            context, config, gateway=gateway, surface=surface,
            ledger=ledger, tick=tick, cache=cache)
    if not config.missing("buttons"):
        runners.buttons = _buttons_runner(
            context, config, gateway=gateway, registry=registry,
            poll_s=poll_s)
    if not config.missing("start-bot"):
        runners.start_bot = _start_bot_runner(
            context, config, gateway=gateway, surface=surface,
            ledger=ledger, cache=cache, poll_s=poll_s)
    wired = {"sparks": runners.sparks is not None,
             "buttons": runners.buttons is not None,
             "start-bot": runners.start_bot is not None}
    runners.wiring = {
        probe: {
            "runner_configured": wired[probe],
            "config_env": list(CONFIG_ENV[probe]),
            "missing_env": config.missing(probe),
        }
        for probe in CONFIG_ENV
    }
    return runners
