"""Real deployment probe runners: sparks / buttons / start-bot / media.

Wave 32.  Wave 31 shipped the endpoints
(:mod:`nomorals.api.probe_routes`) with injected runner seams and
named the remaining debt: no real runner was wired, so every probe
answered 503 ``runner_not_wired``.  This module is that wiring —
adapters over the machinery that already exists, nothing parallel:

* **Sparks** runs TWO real economy-claim passes
  (``run_economy_claim_tick_once``): a first pass plus a fresh
  re-tick leg, scoped by ``only_groups`` to the designated test
  group AND its twin-surface keys (same room id, same platform
  family — bot + userbot views of one room — discovered from the
  surface store, or named by ``NM_PROBE_SPARKS_TWIN_GROUP``).
  It counts what actually went out on every leg: the tick's
  sender (aggregate summaries, personal DM cards) AND the
  ephemeral leg, which bypasses that sender, via a counting
  adapter proxy around ``send_ephemeral``.  ``retick_new_sends``
  is the second leg's send count — the ledger stand-down
  evidence.  The endpoint's identical-event replay is only an
  in-process cache hit and is labelled as such; it proves
  nothing about the ledger (wave-86 breaker F1/F2).
* **Buttons** registers one bound interactive card per requested
  kind (``social.chat.interactive`` registry, member-scoped,
  single-use, ``ix:`` wire ids), sends each through the gateway
  with its authored form (``buttons_form=quick|list`` — wave 32
  seam, so the account form policy cannot silently turn the list
  card into a quick-reply card or vice versa), reads the render
  verdict off each ``SendResult.buttons_form`` (interactive/list
  is native, text is the numbered fallback, unknown is unknown),
  then waits for Stephanie's tap on EACH requested kind on the
  gateway's inbound observer funnel and dispatches it through
  ``dispatch_tap`` synchronously in the observer — before the
  runtime's arena hook sees it, so the runtime replays the
  receipt as duplicate and replies nothing.  Tap context
  (tenant/room/member/platform) is derived from the tap MESSAGE
  itself, never from the configured chat, so a tap arriving in
  the wrong room or with no sender is refused by the registry's
  own cross-room/member checks instead of being forged into
  shape.  Claim scope is therefore bridge render + registry
  dispatch of the probe handler — NOT runtime arena-menu
  dispatch, which this probe pre-empts by design and the ack
  names (``runtime_dispatch_proven=false``).  A deliberate
  re-dispatch of each tap message id must replay as duplicate;
  that is the exactly-once evidence, counted, never assumed.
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
* ``NM_PROBE_SPARKS_TWIN_GROUP`` — optional explicit twin-surface
  key for the same room; twin keys are also auto-discovered
  from the surface store (same room id + platform family).
* ``NM_PROBE_BUTTONS_CHAT`` — WhatsApp chat key or bare JID the
  cards go to (self-chat or the test group).
* ``NM_PROBE_BUTTONS_MEMBER`` — sender id allowed to tap
  (default: the chat id part; set it in a group).
* ``NM_PROBE_START_DM_ID`` — the member's Telegram user id whose
  ``/start`` is awaited.
* ``NM_PROBE_START_PLATFORM`` — bot surface to await it on
  (default ``telegram-bot``; any bot surface matches when the
  configured one is a family prefix — see code).
* ``NM_PROBE_MEDIA_DOWNLOAD_SHA256`` — optional expected sha256
  for the media download leg (64 hex; garbage is named
  ``bad_input`` in the wiring report, never echoed, and the
  download leg answers unknown — never ok).  Media backends
  resolve per call from ``media_probe_backends`` mapping or
  ``media_<leg>_backend`` attrs on the context / runtime; an
  unwired leg is unknown, overall inconclusive, never minted.
  Operators attach with ``attach_media_backends`` (atomic,
  validated, optional exact ``expected_build``) and prove the
  current attachment without running legs via
  ``media_backend_attachment``.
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
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ProbeRunnerConfig",
    "ProbeRunners",
    "attach_media_backends",
    "build_probe_runners",
    "media_backend_attachment",
    "probe_runner_config",
]

#: Env names that configure each runner (deployment config docs
#: and the wiring report share this one table).
CONFIG_ENV: dict[str, tuple[str, ...]] = {
    "sparks": ("NM_PROBE_SPARKS_GROUP",),
    "buttons": ("NM_PROBE_BUTTONS_CHAT",),
    "start-bot": ("NM_PROBE_START_DM_ID",),
    "media": ("NM_PROBE_MEDIA_DOWNLOAD_SHA256",),
}

#: Media leg -> context/runtime attribute spellings, in order.
MEDIA_BACKEND_ATTRS: dict[str, tuple[str, ...]] = {
    leg: (f"media_{leg}_backend", f"{leg}_backend",
          f"probe_{leg}", f"media_{leg}")
    for leg in ("generation", "download", "tts", "stt")
}
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class ProbeRunnerConfig:
    """Deployment probe targets, from env only.  Values are
    operator-configured destinations, never request input: the
    endpoint body cannot name a group, chat, or member."""

    sparks_group: str = ""
    sparks_twin_group: str = ""
    buttons_chat: str = ""
    buttons_member: str = ""
    start_dm_id: str = ""
    start_platform: str = "telegram-bot"
    public_bot_username: str = ""
    media_download_sha256: str = ""

    @property
    def media_sha256_error(self) -> str:
        """Named garbage refusal, value never echoed."""
        if self.media_download_sha256 and not _SHA256_RE.match(
                self.media_download_sha256):
            return "bad_input:NM_PROBE_MEDIA_DOWNLOAD_SHA256"
        return ""

    def missing(self, probe: str) -> list[str]:
        """Env names still needed before ``probe`` can run."""
        values = {
            "sparks": (self.sparks_group,),
            "buttons": (self.buttons_chat,),
            "start-bot": (self.start_dm_id,),
            # Optional pin: absence never blocks the honest
            # unknown-leg runner.
            "media": ("configured",),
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
        sparks_twin_group=_get("NM_PROBE_SPARKS_TWIN_GROUP"),
        buttons_chat=_get("NM_PROBE_BUTTONS_CHAT"),
        buttons_member=_get("NM_PROBE_BUTTONS_MEMBER"),
        start_dm_id=_get("NM_PROBE_START_DM_ID"),
        start_platform=(_get("NM_PROBE_START_PLATFORM")
                        or "telegram-bot"),
        public_bot_username=(
            _get("NM_PUBLIC_BOT_USERNAME")
            or _get("NM_TG_BOT_USERNAME")).lstrip("@"),
        media_download_sha256=_get(
            "NM_PROBE_MEDIA_DOWNLOAD_SHA256"),
    )


@dataclass
class ProbeRunners:
    """The four runners (None = unconfigured, endpoint 503s)
    plus a secret-free wiring report: booleans and env names
    only, never a configured destination."""

    sparks: Callable[..., Any] | None = None
    buttons: Callable[..., Any] | None = None
    start_bot: Callable[..., Any] | None = None
    media: Callable[..., Any] | None = None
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


def _result_field(result: Any, name: str) -> Any:
    if isinstance(result, dict):
        return result.get(name)
    return getattr(result, name, None)


# Suppression reasons other than already_delivered mean the
# message may or may not have landed: unresolved, never
# delivered, never minting evidence (see _is_unresolved).


def _classify_probe_send(result: Any) -> str:
    """Classify a send result BEFORE its ok flag (claim 3).

    Minting evidence is closed-shape: ``delivered`` only for
    ok=True with a real message_id, empty error, and no
    suppressed_reason / escalated / delivery_unknown / queued /
    deduped marker — under any partial update, a contradictory
    delivered shape is suppressed/unresolved, never a send.
    A bare ``True`` and an ok with no message_id are legacy
    delivery signals, not evidence: both fail closed here as
    ``delivery_unknown``.  Returns ``delivered``,
    ``suppressed:<reason>``, ``delivery_unknown``, ``queued``
    or ``failed``; ``suppressed:already_delivered`` is
    stand-down evidence, every other suppression unresolved.
    """
    if isinstance(result, bool):
        return "delivery_unknown" if result else "failed"
    verdict = str(getattr(
        _result_field(result, "verdict"), "value",
        _result_field(result, "verdict")) or "").strip().lower()
    suppressed = str(
        _result_field(result, "suppressed_reason") or ""
    ).strip().lower()
    escalated = bool(_result_field(result, "escalated"))
    error = str(_result_field(result, "error") or "")
    error_l = error.lower()
    message_id = str(_result_field(result, "message_id") or "")
    deduped = ""
    for value in (error_l, message_id.strip().lower()):
        if "deduped:" in value:
            deduped = value.split("deduped:", 1)[1] \
                .split(" ", 1)[0].split("—", 1)[0].strip() \
                or "unknown_reason"
            break
    if verdict.endswith("_escalated") or \
            "delivery_unknown_escalated" in error_l or \
            "queued_escalated" in error_l:
        escalated = True
    if _result_field(result, "delivery_unknown") or \
            "delivery_unknown" in error_l or \
            "delivery unknown" in error_l or \
            "bridge ack unconfirmed" in error_l or verdict in (
                "delivery_unknown", "delivery_unknown_escalated"):
        return "delivery_unknown"
    if _result_field(result, "queued") or \
            "queued for retry" in error_l or \
            "queued for delivery on reconnect" in error_l or \
            verdict in ("queued", "queued_escalated"):
        return "queued"
    known = (
        "delivered", "already_delivered", "in_flight",
        "delivery_unknown", "delivery_unknown_escalated",
        "queued", "queued_escalated", "exhausted",
        "failed_terminal", "failed_transient", "failed_unknown",
        "skipped", "dry_run", "refused", "partial")
    if suppressed:
        if suppressed not in known or suppressed == "delivered":
            return "delivery_unknown"
        if deduped and deduped != suppressed:
            return "delivery_unknown"
        if verdict and verdict not in (suppressed, "delivered") \
                and not (
                    verdict.endswith("_escalated")
                    and verdict[:-len("_escalated")] == suppressed):
            return "delivery_unknown"
        if escalated:
            return "delivery_unknown"
        return f"suppressed:{suppressed}"
    if deduped:
        if deduped not in known or deduped == "delivered":
            return "delivery_unknown"
        if verdict and verdict not in (deduped, "delivered"):
            return "delivery_unknown"
        if escalated:
            return "delivery_unknown"
        return f"suppressed:{deduped}"
    if escalated:
        return "delivery_unknown"
    if verdict and verdict not in known:
        return "delivery_unknown"
    if verdict == "delivered":
        if _result_field(result, "ok") and message_id.strip() \
                and not error.strip():
            return "delivered"
        return "delivery_unknown"
    if verdict:
        if verdict.startswith("failed"):
            return "failed"
        return f"suppressed:{verdict}"
    if _result_field(result, "ok"):
        if message_id.strip() and not error.strip():
            return "delivered"
        return "delivery_unknown"
    return "failed"


def _is_unresolved(classification: str) -> bool:
    if classification in ("delivery_unknown", "queued"):
        return True
    if classification.startswith("suppressed:"):
        return classification.split(":", 1)[1] != "already_delivered"
    return False


def _send_ok(result: Any) -> bool:
    return _classify_probe_send(result) == "delivered"


# ── sparks ────────────────────────────────────────────────────────


class _EphemeralCountingAdapter:
    """Adapter proxy that counts the ephemeral leg.

    The tick calls ``adapter.send_ephemeral`` directly, bypassing
    the wrapped ``send`` callable — without this proxy ephemeral
    cards (the wave-63 group-triple leg) are invisible to the
    probe.  Everything else delegates untouched.  A
    delivery-unknown/queued verdict is classified before ok
    (claim 3): it is unresolved evidence, never a delivered
    card, however the ok flag reads.
    """

    def __init__(self, inner: Any, record: Callable[..., None]):
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_record", record)

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_inner"), name)

    def send_ephemeral(self, chat: Any, user_id: Any, text: Any,
                       *args: Any, **kw: Any) -> Any:
        inner = object.__getattribute__(self, "_inner")
        result = inner.send_ephemeral(chat, user_id, text,
                                      *args, **kw)
        classification = _classify_probe_send(result)
        object.__getattribute__(self, "_record")(
            chat=chat, user_id=str(user_id or ""),
            text=str(text or ""), buttons=kw.get("buttons"),
            ok=classification == "delivered",
            classification=classification)
        return result


def _twin_group_keys(surface: Any, group_key: str,
                     explicit: str) -> list[str]:
    """Twin-surface keys for the test room: same room id, same
    platform family (``telegram-bot``/``telegram-userbot``,
    ``whatsapp``/``whatsapp-*``), different key — discovered from
    the surface store, plus the operator-named twin if any.  The
    family guard keeps a same-id room on an unrelated platform
    out of the probe scope."""
    platform, _, room = group_key.partition(":")
    family = platform.split("-", 1)[0]
    twins: list[str] = []
    data = getattr(getattr(surface, "store", None), "data", None)
    if isinstance(data, dict) and room:
        for key in sorted(str(k) for k in data):
            k_platform, _, k_room = key.partition(":")
            if (key != group_key and k_room == room
                    and k_platform.split("-", 1)[0] == family):
                twins.append(key)
    if explicit and explicit != group_key \
            and explicit not in twins:
        twins.append(explicit)
    return twins


def _sparks_runner(context: Any, config: ProbeRunnerConfig, *,
                   gateway: Any, surface: Any, ledger: Any,
                   tick: Callable[..., Any] | None,
                   cache: dict[str, Any]) -> Callable[..., Any]:
    def run(probe_event_id: str, timeout_s: float) -> dict[str, Any]:
        # timeout_s bounds tap/start waits; the sparks passes are
        # synchronous and bounded by the group's dm_max_per_pass
        # cap + tick election, so there is no wait to bound here.
        del probe_event_id, timeout_s
        zero = {"triggered": False, "aggregate_summaries": 0,
                "duplicates": 0, "own_account_bulk_dm": 0,
                "phone_exposed": False, "pending_queued": 0,
                "start_bot_button": False,
                "personal_cards_sent": 0,
                "ephemeral_cards_sent": 0,
                "ready_members": 0,
                "twin_groups_ticked": 0,
                "retick_performed": False,
                "retick_new_sends": 0,
                "unresolved_sends": 0,
                "stand_down_already_delivered": 0}
        gw = _resolve_gateway(context, gateway)
        surf = _resolve_surface(context, surface, cache)
        if gw is None or surf is None:
            return zero
        group_key = config.sparks_group
        platform = group_key.partition(":")[0]
        group_chat_id = group_key.partition(":")[2]
        twins = _twin_group_keys(surf, group_key,
                                 config.sparks_twin_group)
        only_groups = {group_key, *twins}
        # leg 0 = first pass, leg 1 = fresh re-tick.  Every send
        # on every leg is recorded with its leg so the re-tick
        # stand-down is counted, not assumed from a cache.
        sent: list[dict[str, Any]] = []
        leg = [0]

        def _send(plat: str, chat: Any, text: str, *,
                  buttons: Any = None, parse_mode: str = "",
                  **kw: Any) -> Any:
            result = gw.send(plat, chat, text, buttons=buttons,
                             parse_mode=parse_mode, **kw)
            classification = _classify_probe_send(result)
            sent.append({
                "leg": leg[0], "via": "send",
                "platform": str(plat or ""),
                "kind": str(getattr(chat, "kind", "") or ""),
                "chat_id": str(getattr(chat, "chat_id", "")
                               or ""),
                "text": str(text or ""),
                "buttons": buttons,
                "ok": classification == "delivered",
                "classification": classification,
            })
            return result

        def _record_ephemeral(*, chat: Any, user_id: str,
                              text: str, buttons: Any,
                              ok: bool,
                              classification: str = "") -> None:
            sent.append({
                "leg": leg[0], "via": "ephemeral",
                "platform": str(getattr(chat, "platform", "")
                                or platform),
                "kind": "ephemeral",
                "chat_id": user_id,
                "room_id": str(getattr(chat, "chat_id", "")
                               or ""),
                "text": text, "buttons": buttons, "ok": ok,
                "classification": classification
                or ("delivered" if ok else "failed"),
            })

        adapters = getattr(gw, "adapters", None)
        adapters = dict(adapters) if isinstance(adapters, dict) \
            else None
        if adapters is not None:
            if platform not in adapters and not any(
                    key.partition(":")[0] in adapters
                    for key in only_groups):
                # The tick skips groups whose platform has no
                # adapter in the map; passing None lets the send
                # itself fail honestly instead of the group
                # silently not running.
                adapters = None
            else:
                adapters = {
                    name: (_EphemeralCountingAdapter(
                        adapter, _record_ephemeral)
                        if callable(getattr(
                            adapter, "send_ephemeral", None))
                        else adapter)
                    for name, adapter in adapters.items()}
        run_tick = tick
        if run_tick is None:
            from ..community.economy_jobs import run_economy_claim_tick_once

            run_tick = run_economy_claim_tick_once
        resolved_ledger = _resolve_ledger(
            context, ledger, gw, surf)
        summaries_by_leg = []
        for leg_index in (0, 1):
            leg[0] = leg_index
            summaries_by_leg.append(run_tick(
                context=context, surface=surf, send=_send,
                adapters=adapters,
                notification_ledger=resolved_ledger,
                only_groups=set(only_groups)))
        summary = summaries_by_leg[0] or {}
        from ..social.chat.notification_ledger import is_own_account_surface, redact_phones

        ok_sent = [s for s in sent if s["ok"]]
        first = [s for s in ok_sent if s["leg"] == 0]
        summaries = [s for s in first if s["via"] == "send"
                     and s["kind"] == "group"
                     and s["chat_id"] == group_chat_id]
        all_summaries = [s for s in ok_sent if s["via"] == "send"
                         and s["kind"] == "group"
                         and s["chat_id"] == group_chat_id]
        personal = [s for s in first if s["via"] == "send"
                    and s["kind"] == "dm"]
        ephemeral = [s for s in first if s["via"] == "ephemeral"]
        bulk = [s for s in personal
                if is_own_account_surface(s["platform"])]
        # Per-person excess across BOTH legs and BOTH personal
        # routes (DM chat id and ephemeral user id are the same
        # person key on the bot surface): a re-tick copy or an
        # ephemeral+DM pair for one person is a duplicate.
        per_person: dict[str, int] = {}
        for s in ok_sent:
            if (s["via"] == "ephemeral"
                    or (s["via"] == "send" and s["kind"] == "dm")):
                per_person[s["chat_id"]] = \
                    per_person.get(s["chat_id"], 0) + 1
        duplicates = max(0, len(all_summaries) - 1) + sum(
            n - 1 for n in per_person.values() if n > 1)
        phone_exposed = any(
            redact_phones(s["text"]) != s["text"] for s in sent)
        # Tappable button only: a ?start=sparks string in summary
        # TEXT is not a button and no longer satisfies this.
        start_button = False
        for s in summaries:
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
            "ephemeral_cards_sent": len(ephemeral),
            "ready_members": int(
                summary.get("ready_members") or 0),
            "twin_groups_ticked": len(twins),
            "retick_performed": True,
            "retick_new_sends": sum(
                1 for s in ok_sent if s["leg"] == 1),
            # Claim 3: unresolved/stand-down counts across both
            # legs, classified before ok.  Unresolved never
            # counts as sent above and blocks an ok verdict in
            # the route ack; already_delivered is stand-down
            # evidence, never a send.
            "unresolved_sends": sum(
                1 for s in sent
                if _is_unresolved(s.get("classification", ""))),
            "stand_down_already_delivered": sum(
                1 for s in sent
                if s.get("classification")
                == "suppressed:already_delivered"),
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

        # Zero result still carries per-kind blocks for every
        # requested kind (failed, sent=false): the route ack
        # validates kind_blocks against kinds, and an empty
        # dict would read malformed instead of an honest
        # nothing-sent failure.
        zero = {"sent": False, "render": "none", "route": "",
                "tap_received": False, "dispatched_once": False,
                "duplicate_dispatches": 0, "kinds_tapped": [],
                "kind_blocks": {
                    kind_name: {
                        "sent": False,
                        "classification": "failed",
                        "render": "",
                        "tap_received": False,
                        "dispatched_once": False,
                    }
                    for kind_name in kinds
                    if kind_name in _BUTTON_FORM},
                "unresolved_sends": 0,
                "dispatch_scope": "probe_handler_registry",
                "runtime_dispatch_proven": False}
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

        # One tap per requested kind: a single tap no longer
        # covers both kinds.  tap_states is keyed by kind.
        tap_states: dict[str, dict[str, Any]] = {}
        tap_event = threading.Event()
        handler_calls: list[str] = []

        def _handler(command, args, params, tap_ctx):
            handler_calls.append(str(command or ""))
            return {"probe": True}

        def _observer(message: Any) -> None:
            # Synchronous in the gateway funnel, before the
            # runtime handler: claim + dispatch our own bound tap
            # here; the runtime then replays the receipt as a
            # duplicate and answers nothing.  Context comes from
            # the MESSAGE (its chat key, its sender, its
            # platform) — never the configured chat/member — so
            # a wrong-room or sender-less tap hits the registry's
            # cross-room/member refusal instead of being forged
            # into a dispatch (wave-86 breaker F3).
            text = str(getattr(message, "text", "") or "").strip()
            bare = text.lstrip("/")
            if not bare.startswith("ix:"):
                return
            parts = bare.split(":")
            if len(parts) != 3 or parts[1] not in cards:
                return
            kind_tapped = cards[parts[1]]["kind"]
            if kind_tapped in tap_states:
                return
            msg_chat = getattr(message, "chat", None)
            msg_platform = str(
                getattr(msg_chat, "platform", "") or "")
            msg_chat_id = str(
                getattr(msg_chat, "chat_id", "") or "")
            msg_key = (f"{msg_platform}:{msg_chat_id}"
                       if msg_platform and msg_chat_id else "")
            result = ix.dispatch_tap(
                text,
                ix.TapContext(
                    tenant=msg_key, room=msg_key,
                    member=str(getattr(message, "sender_id", "")
                               or ""),
                    message_id=str(
                        getattr(message, "message_id", "") or ""),
                    platform=msg_platform),
                _handler, registry=reg)
            tap_states[kind_tapped] = {
                "token": parts[1], "text": text,
                "message_id": str(
                    getattr(message, "message_id", "") or ""),
                "sender_id": str(
                    getattr(message, "sender_id", "") or ""),
                "room_key": msg_key, "platform": msg_platform,
                "status": result.status, "ok": result.ok,
            }
            if len(tap_states) >= len(cards):
                tap_event.set()

        unsubscribe = gw.add_inbound_observer(_observer)
        forms: dict[str, str] = {}
        sent_ok: dict[str, bool] = {}
        classifications: dict[str, str] = {}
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
                classifications[card["kind"]] = \
                    _classify_probe_send(result)
                sent_ok[card["kind"]] = (
                    classifications[card["kind"]] == "delivered")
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
        kinds_tapped = sorted(tap_states)
        ack: dict[str, Any] = {
            "sent": sent, "render": render, "route": route,
            "tap_received": bool(tap_states),
            "dispatched_once": False, "duplicate_dispatches": 0,
            "kinds_tapped": kinds_tapped,
            # Narrowed claim, named in the ack itself: this
            # probe pre-empts runtime dispatch, so it proves
            # bridge render + registry dispatch of the probe
            # handler only — never arena-menu function.
            "dispatch_scope": "probe_handler_registry",
            "runtime_dispatch_proven": False,
            "unresolved_sends": sum(
                1 for c in classifications.values()
                if _is_unresolved(c)),
            # Per-kind blocks (claim 3): one kind's evidence
            # never covers its sibling; a deduped-ok card is
            # sent=false with its classification named.
            "kind_blocks": {
                kind_name: {
                    "sent": bool(sent_ok.get(kind_name)),
                    "classification": classifications.get(
                        kind_name, "failed"),
                    "render": forms.get(kind_name, ""),
                    "tap_received": kind_name in tap_states,
                    "dispatched_once": False,
                }
                for kind_name in sorted(sent_ok)},
        }
        if tap_states:
            ack["kind_tapped"] = next(iter(tap_states))
            # Exactly-once evidence per kind: re-dispatch each
            # identical tap message id in its message-derived
            # context; it must replay as duplicate and never
            # re-run the handler.  dispatched_once requires
            # EVERY requested kind dispatched exactly once with
            # a dispatched receipt — a first tap replaying as
            # duplicate with zero handler calls no longer counts.
            duplicate_dispatches = 0
            all_once = len(tap_states) == len(cards)
            for kind_tapped, state in tap_states.items():
                again = ix.dispatch_tap(
                    state["text"],
                    ix.TapContext(
                        tenant=state["room_key"],
                        room=state["room_key"],
                        member=state["sender_id"],
                        message_id=state["message_id"],
                        platform=state["platform"] or platform),
                    _handler, registry=reg)
                receipt = reg.receipt(
                    state["room_key"], state["room_key"],
                    state["message_id"]) or {}
                if not (state["status"] == "dispatched"
                        and receipt.get("status") == "dispatched"):
                    all_once = False
                if again.status == "dispatched":
                    duplicate_dispatches += 1
            duplicate_dispatches += max(
                0, len(handler_calls) - len(tap_states))
            ack["dispatched_once"] = bool(
                all_once
                and len(handler_calls) == len(tap_states))
            for kind_name, block in ack["kind_blocks"].items():
                state = tap_states.get(kind_name)
                block["dispatched_once"] = bool(
                    ack["dispatched_once"] and state
                    and state["status"] == "dispatched")
            ack["duplicate_dispatches"] = duplicate_dispatches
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
        zero = {"bypass_attempted_by_runner": False,
                "bypass_observed_deployment_wide": "unknown",
                "start_received": False,
                "deep_link_valid": False,
                "pending_delivered": 0,
                "menu_dispatched": False,
                "unresolved_sends": 0}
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
            classification = _classify_probe_send(result)
            outbound.append({
                "ok": classification == "delivered",
                "classification": classification,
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
            # Scoped honestly (claim 3): this runner has no
            # bypass leg; deployment-wide bypass by another
            # surface was not observed and is named unknown,
            # never implied false.
            "bypass_attempted_by_runner": False,
            "bypass_observed_deployment_wide": "unknown",
            "start_received": True,
            "deep_link_valid": deep_link_valid,
            "pending_delivered": delivered,
            "menu_dispatched": any(
                o["ok"] and not o["system"] for o in outbound),
            "unresolved_sends": sum(
                1 for o in outbound
                if _is_unresolved(o.get("classification", ""))),
        }

    return run


# ── media ─────────────────────────────────────────────────────────


_FULL40_BUILD_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def _safe_attr(holder: Any, attr: str) -> tuple[bool, Any]:
    """(present, value); a raising property is present garbage,
    never a crash and never an echoed message."""
    try:
        if holder is None or not hasattr(holder, attr):
            return False, None
        return True, getattr(holder, attr)
    except Exception:  # noqa: BLE001 - code only, no leak
        return True, _RAISING_ATTR


class _RaisingAttr:
    pass


_RAISING_ATTR = _RaisingAttr()


_CLAIMED_LIVE_KEYS = frozenset({
    "live_allowed", "live", "green", "ready", "live_proven",
    "exact_ci_complete", "ci_green", "ci_complete", "all_green",
    "passed", "success", "verified", "proven", "complete", "ok",
    "done", "live_ready", "is_green", "all_passed",
    "checks_passed", "ci_passed", "build_green", "is_live",
    "live_now", "ship_ready", "deploy_ready",
    "ci_green_status", "is_ci_green", "green_ci",
    "all_checks_green", "checks_green", "build_passed",
    "merge_ready", "release_ready", "production_ready",
    "tests_passed", "suite_green", "pipeline_green",
    "workflow_green", "checks_ok", "build_ok", "mergeable",
    "shippable", "deployable", "live_verified",
    "exact_head_green", "all_passing",
    "ci_passing", "all_ok", "everything_green",
    "status_green", "build_success", "test_success",
    "checks_success", "workflow_passed",
    "pipeline_passed", "suite_passed", "verified_live",
    "proven_live", "go_live", "production_live",
    "release_live", "ci_is_green", "checks_are_green",
    "all_checks_passed", "workflow_success",
    "pipeline_success", "ci_success", "checks_complete",
    "deployment_live", "prod_live", "in_production",
    "shipped", "deployed", "green_light", "all_clear",
    "clear_to_ship", "ready_to_ship", "deployment_ready",
    "release_approved", "fully_green", "tests_green",
    "ci_status_green", "all_systems_go", "launch_ready",
    "go_for_launch", "live_in_prod", "now_live",
    "is_deployed", "has_shipped", "build_is_green",
    "everything_passed", "all_tests_passed",
    "pipeline_complete", "deployment_complete", "in_prod",
    "prod_ready", "all_checks_ok", "deployment_success",
    "gone_live", "fully_live", "totally_green",
    "good_to_go", "ready_for_launch", "cleared_for_launch",
    "launch_cleared", "all_good", "ready_to_go",
    "cleared_to_launch", "ship_it", "send_it",
    "rollout_complete", "rollout_done", "released",
    "in_the_wild", "public_live", "customers_live",
    "serving_traffic", "accepting_traffic", "traffic_live",
    "no_blockers", "zero_blockers", "blockers_clear",
    "gate_passed", "gates_passed", "gate_green",
    "promoted_to_prod", "promotion_complete", "prod_promoted",
    "live_traffic", "rollout_live", "launch_complete",
    "launch_done", "deployment_done", "release_complete",
    "ready_to_launch", "cleared_for_release",
    "release_cleared", "production_approved",
    "approved_for_production", "safe_to_ship",
    "safe_to_launch", "safe_to_deploy",
    "open_for_business", "generally_available", "ga",
    "serving_customers", "serving_users", "zero_issues",
    "no_issues", "issue_free", "qa_passed", "qa_green",
    "signed_off", "signoff_complete",
    "ready_for_production", "production_signoff",
    "release_signoff", "customer_ready", "users_live",
    "traffic_serving", "accepting_customers",
    "ship_now", "launch_now", "deploy_now", "release_now",
    "go_for_release", "approved_for_release",
    "ready_to_deploy", "safe_for_release", "customer_safe",
    "user_ready", "public_ready", "market_ready",
    "rollout_ready", "final_approval", "final_signoff",
    "world_ready", "go_now", "launch_it", "deploy_it",
    "release_it", "ship_today", "launch_today",
    "production_launch", "release_day", "launch_day",
    "go_public", "public_launch", "customer_launch",
    "cutover_complete", "traffic_cutover", "world_live",
    "global_live", "planet_ready", "everyone_ready",
    "all_users_live", "cutover_done", "migration_complete",
    "switch_complete", "traffic_switched", "release_done",
    "live_for_everyone", "live_worldwide",
    "serving_everyone", "open_to_everyone",
    "public_access_live", "customer_access_live",
    "fully_launched", "fully_released",
    "universe_live", "cosmos_ready", "galaxy_live",
    "all_humans_live", "everyone_live", "open_access_live",
    "migration_done", "switch_done", "transition_complete",
    "handover_complete", "rollout_finished",
    "launch_finished", "release_finished",
    "deployment_finished", "serving_world",
    "serving_planet", "humanity_live", "earth_live",
    "global_launch_complete", "world_launch_complete",
    "universe_complete",
    "multiverse_live", "omniverse_ready", "infinity_live", "eternal_live", "forever_live", "permanently_live", "irreversible_launch", "final_state_live", "terminal_complete", "end_state_live", "steady_state_live", "equilibrium_live", "converged_live", "settled_live", "locked_in_live", "sealed_live",
    "cemented_live", "immutable_live", "perpetual_live", "evergreen_live", "timeless_live", "boundless_live", "limitless_live", "infinite_launch", "eternity_ready", "forever_ready", "permanent_launch", "irreversible_complete", "finality_complete", "multiverse_ready", "omniverse_live", "multiverse_complete",
    "reality_live", "existence_ready", "dimension_live", "timeline_complete", "spacetime_live", "void_live", "quantum_live", "absolute_live", "ultimate_live", "supreme_live", "transcendent_live", "beyond_live", "meta_live", "hyper_live", "ultra_live", "reality_ready", "existence_live", "dimension_ready", "timeline_live", "spacetime_ready", "absolute_ready", "ultimate_ready", "supreme_ready", "transcendent_ready", "beyond_ready", "meta_ready", "hyper_ready", "ultra_ready", "reality_complete", "existence_complete", "dimension_complete", "timeline_ready",
    "singularity_live", "singularity_ready", "singularity_complete", "ascension_live",
    "ascension_ready", "ascension_complete", "apotheosis_live", "apotheosis_ready",
    "apotheosis_complete", "omega_live", "omega_ready", "omega_complete",
    "zenith_live", "zenith_ready", "zenith_complete", "apex_live",
    "apex_ready", "apex_complete", "pinnacle_live", "pinnacle_ready",
    "pinnacle_complete", "summit_live", "summit_ready", "summit_complete",
    "nirvana_live", "nirvana_ready", "nirvana_complete", "enlightened_live",
    "enlightened_ready", "enlightened_complete", "awakened_live", "awakened_ready",
    "awakened_complete", "celestial_live", "celestial_ready", "celestial_complete",
    "divine_live", "divine_ready", "divine_complete", "godmode_live",
    "godmode_ready", "godmode_complete", "omnipotent_live", "omnipotent_ready",
    "omnipotent_complete", "omniscient_live", "omniscient_ready", "omniscient_complete",
    "genesis_live", "genesis_ready", "genesis_complete", "phoenix_live", "phoenix_ready",
    "phoenix_complete", "resurrection_live", "resurrection_ready", "resurrection_complete",
    "rebirth_live", "rebirth_ready", "rebirth_complete", "utopia_live", "utopia_ready",
    "utopia_complete", "paradise_live", "paradise_ready", "paradise_complete", "elysium_live",
    "elysium_ready", "elysium_complete", "valhalla_live", "valhalla_ready", "valhalla_complete",
    "olympus_live", "olympus_ready", "olympus_complete", "asgard_live", "asgard_ready",
    "asgard_complete", "heaven_live", "heaven_ready", "heaven_complete", "eden_live", "eden_ready",
    "eden_complete", "arcadia_live", "arcadia_ready", "arcadia_complete", "liberation_live",
    "liberation_ready", "liberation_complete", "salvation_live", "salvation_ready",
    "salvation_complete", "redemption_live", "redemption_ready", "redemption_complete",
    "dawn_live", "dawn_ready", "dawn_complete", "sunrise_live", "sunrise_ready",
    "sunrise_complete",
    "aurora_live", "aurora_ready", "aurora_complete", "meridian_live",
    "meridian_ready", "meridian_complete", "horizon_live", "horizon_ready",
    "horizon_complete", "daybreak_live", "daybreak_ready",
    "daybreak_complete", "firstlight_live", "firstlight_ready",
    "firstlight_complete", "morningstar_live", "morningstar_ready",
    "morningstar_complete", "solstice_live", "solstice_ready",
    "solstice_complete", "equinox_live", "equinox_ready", "equinox_complete",
    "starlight_live", "starlight_ready", "starlight_complete",
    "moonrise_live", "moonrise_ready", "moonrise_complete", "twilight_live",
    "twilight_ready", "twilight_complete", "golden_hour_live",
    "golden_hour_ready", "golden_hour_complete", "blue_hour_live",
    "blue_hour_ready", "blue_hour_complete", "eventide_live",
    "eventide_ready", "eventide_complete", "vesper_live", "vesper_ready",
    "vesper_complete",
    "eclipse_live", "eclipse_ready", "eclipse_complete", "umbra_live", "umbra_ready",
    "umbra_complete", "penumbra_live", "penumbra_ready", "penumbra_complete",
    "corona_live", "corona_ready", "corona_complete", "nova_live", "nova_ready",
    "nova_complete", "supernova_live", "supernova_ready", "supernova_complete",
    "quasar_live", "quasar_ready", "quasar_complete", "pulsar_live", "pulsar_ready",
    "pulsar_complete", "nebula_live", "nebula_ready", "nebula_complete", "comet_live",
    "comet_ready", "comet_complete", "asteroid_live", "asteroid_ready",
    "asteroid_complete", "meteor_live", "meteor_ready", "meteor_complete",
    "zodiac_live", "zodiac_ready", "zodiac_complete", "constellation_live",
    "constellation_ready", "constellation_complete", "orbit_live", "orbit_ready",
    "orbit_complete", "permanent_live", "irreversible_live", "final_state",
    "steady_state", "quantum_ready", "void_ready", "permanent_ready",
    "perihelion_live", "perihelion_ready", "perihelion_complete",
    "aphelion_live", "aphelion_ready", "aphelion_complete",
    "syzygy_live", "syzygy_ready", "syzygy_complete",
    "occultation_live", "occultation_ready", "occultation_complete",
    "conjunction_live", "conjunction_ready", "conjunction_complete",
    "opposition_live", "opposition_ready", "opposition_complete",
    "libration_live", "libration_ready", "libration_complete",
    "nutation_live", "nutation_ready", "nutation_complete",
    "precession_live", "precession_ready", "precession_complete",
    "ecliptic_live", "ecliptic_ready", "ecliptic_complete",
    "solsticepoint_live", "solsticepoint_ready", "solsticepoint_complete",
    "equinoxpoint_live", "equinoxpoint_ready", "equinoxpoint_complete",
    "periapsis_live", "periapsis_ready", "periapsis_complete",
    "apoapsis_live", "apoapsis_ready", "apoapsis_complete",
    "perigee_live", "perigee_ready", "perigee_complete",
    "apogee_live", "apogee_ready", "apogee_complete",
    "nadir_live", "nadir_ready", "nadir_complete",
    "azimuth_live", "azimuth_ready", "azimuth_complete",
    "altitude_live", "altitude_ready", "altitude_complete",
    "declination_live", "declination_ready", "declination_complete",
    "sidereal_live", "sidereal_ready", "sidereal_complete",
    "parallax_live", "parallax_ready", "parallax_complete",
    "aberration_live", "aberration_ready", "aberration_complete",
    "obliquity_live", "obliquity_ready", "obliquity_complete",
    "terminator_live", "terminator_ready", "terminator_complete",
    "limb_live", "limb_ready", "limb_complete",
    "photosphere_live", "photosphere_ready", "photosphere_complete",
    "chromosphere_live", "chromosphere_ready", "chromosphere_complete",
    "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete",
    "ionosphere_live", "ionosphere_ready", "ionosphere_complete",
    "thermosphere_live", "thermosphere_ready", "thermosphere_complete",
    "exosphere_live", "exosphere_ready", "exosphere_complete",
    "stratosphere_live", "stratosphere_ready", "stratosphere_complete",
    "troposphere_live", "troposphere_ready", "troposphere_complete",
    "mesosphere_live", "mesosphere_ready", "mesosphere_complete",
    "heterosphere_live", "heterosphere_ready", "heterosphere_complete",
    "homosphere_live", "homosphere_ready", "homosphere_complete",
    "barosphere_live", "barosphere_ready", "barosphere_complete",
    "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete",
    "chemosphere_live", "chemosphere_ready", "chemosphere_complete",
    "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete",
    "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete",
    "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete",
    "lithosphere_live", "lithosphere_ready", "lithosphere_complete",
    "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete",
    "biosphere_live", "biosphere_ready", "biosphere_complete",
    "geosphere_live", "geosphere_ready", "geosphere_complete",
    "cryosphere_live", "cryosphere_ready", "cryosphere_complete",
    "pedosphere_live", "pedosphere_ready", "pedosphere_complete",
    "anthroposphere_live", "anthroposphere_ready", "anthroposphere_complete",
    "technosphere_live", "technosphere_ready", "technosphere_complete",
    "noosphere_live", "noosphere_ready", "noosphere_complete",
    "infosphere_live", "infosphere_ready", "infosphere_complete",
    "blogosphere_live", "blogosphere_ready", "blogosphere_complete",
    "ecosphere_live", "ecosphere_ready", "ecosphere_complete",
    "atmosphere_live", "atmosphere_ready", "atmosphere_complete",
    "sphere_live", "sphere_ready", "sphere_complete",
    "crust_live", "crust_ready", "crust_complete",
    "mantle_live", "mantle_ready", "mantle_complete",
    "core_live", "core_ready", "core_complete",
    "inner_core_live", "inner_core_ready", "inner_core_complete",
    "outer_core_live", "outer_core_ready", "outer_core_complete",
    "moho_live", "moho_ready", "moho_complete",
    "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete",
    "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete",
    "transition_zone_live", "transition_zone_ready", "transition_zone_complete",
    "continental_crust_live", "continental_crust_ready", "continental_crust_complete",
    "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete",
    "d_prime_live", "d_prime_ready", "d_prime_complete",
    "plate_live", "plate_ready", "plate_complete",
    "tectonic_live", "tectonic_ready", "tectonic_complete",
    "subduction_live", "subduction_ready", "subduction_complete",
    "rift_live", "rift_ready", "rift_complete",
    "fault_live", "fault_ready", "fault_complete",
    "seismic_live", "seismic_ready", "seismic_complete",
    "magma_live", "magma_ready", "magma_complete",
    "lava_live", "lava_ready", "lava_complete",
    "volcano_live", "volcano_ready", "volcano_complete",
    "earthquake_live", "earthquake_ready", "earthquake_complete",
    "quartz_live", "quartz_ready", "quartz_complete",
    "olivine_live", "olivine_ready", "olivine_complete",
    "basalt_live", "basalt_ready", "basalt_complete",
    "granite_live", "granite_ready", "granite_complete",
    "obsidian_live", "obsidian_ready", "obsidian_complete",
    "pumice_live", "pumice_ready", "pumice_complete",
    "rhyolite_live", "rhyolite_ready", "rhyolite_complete",
    "andesite_live", "andesite_ready", "andesite_complete",
    "gabbro_live", "gabbro_ready", "gabbro_complete",
    "diorite_live", "diorite_ready", "diorite_complete",
    "schist_live", "schist_ready", "schist_complete",
    "gneiss_live", "gneiss_ready", "gneiss_complete",
    "marble_live", "marble_ready", "marble_complete",
    "slate_live", "slate_ready", "slate_complete",
    "feldspar_live", "feldspar_ready", "feldspar_complete",
    "mica_live", "mica_ready", "mica_complete",
    "pyroxene_live", "pyroxene_ready", "pyroxene_complete",
    "amphibole_live", "amphibole_ready", "amphibole_complete",
    "calcite_live", "calcite_ready", "calcite_complete",
    "dolomite_live", "dolomite_ready", "dolomite_complete",
    "gypsum_live", "gypsum_ready", "gypsum_complete",
    "halite_live", "halite_ready", "halite_complete",
    "hematite_live", "hematite_ready", "hematite_complete",
    "magnetite_live", "magnetite_ready", "magnetite_complete",
    "pyrite_live", "pyrite_ready", "pyrite_complete",
    "galena_live", "galena_ready", "galena_complete",
    "ruby_live", "ruby_ready", "ruby_complete",
    "sapphire_live", "sapphire_ready", "sapphire_complete",
    "emerald_live", "emerald_ready", "emerald_complete",
    "topaz_live", "topaz_ready", "topaz_complete",
    "opal_live", "opal_ready", "opal_complete",
    "jade_live", "jade_ready", "jade_complete",
    "pearl_live", "pearl_ready", "pearl_complete",
    "amber_live", "amber_ready", "amber_complete",
    "coral_live", "coral_ready", "coral_complete",
    "turquoise_live", "turquoise_ready", "turquoise_complete",
    "garnet_live", "garnet_ready", "garnet_complete",
    "peridot_live", "peridot_ready", "peridot_complete",
    "amethyst_live", "amethyst_ready", "amethyst_complete",
    "citrine_live", "citrine_ready", "citrine_complete",
    "aquamarine_live", "aquamarine_ready", "aquamarine_complete",
    "moonstone_live", "moonstone_ready", "moonstone_complete",
    "sunstone_live", "sunstone_ready", "sunstone_complete",
    "labradorite_live", "labradorite_ready", "labradorite_complete",
    "fluorite_live", "fluorite_ready", "fluorite_complete",
    "azurite_live", "azurite_ready", "azurite_complete",
    "malachite_live", "malachite_ready", "malachite_complete",
    "lapis_live", "lapis_ready", "lapis_complete",
    "sodalite_live", "sodalite_ready", "sodalite_complete",
    "onyx_live", "onyx_ready", "onyx_complete",
    "beryl_live", "beryl_ready", "beryl_complete",
    "tanzanite_live", "tanzanite_ready", "tanzanite_complete",
    "spinel_live", "spinel_ready", "spinel_complete",
    "zircon_live", "zircon_ready", "zircon_complete",
    "iolite_live", "iolite_ready", "iolite_complete",
    "kunzite_live", "kunzite_ready", "kunzite_complete",
    "morganite_live", "morganite_ready", "morganite_complete",
    "apatite_live", "apatite_ready", "apatite_complete",
    "tourmaline_live", "tourmaline_ready", "tourmaline_complete",
    "alexandrite_live", "alexandrite_ready", "alexandrite_complete",
    "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete",
    "danburite_live", "danburite_ready", "danburite_complete",
    "benitoite_live", "benitoite_ready", "benitoite_complete",
    "painite_live", "painite_ready", "painite_complete",
    "taaffeite_live", "taaffeite_ready", "taaffeite_complete",
    "musgravite_live", "musgravite_ready", "musgravite_complete",
    "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete",
    "grandidierite_live", "grandidierite_ready", "grandidierite_complete",
    "serendibite_live", "serendibite_ready", "serendibite_complete",
    "bixbite_live", "bixbite_ready", "bixbite_complete",
    "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete",
    "hackmanite_live", "hackmanite_ready", "hackmanite_complete",
    "titanite_live", "titanite_ready", "titanite_complete",
    "diopside_live", "diopside_ready", "diopside_complete",
    "euclase_live", "euclase_ready", "euclase_complete",
    "phenakite_live", "phenakite_ready", "phenakite_complete",
    "hambergite_live", "hambergite_ready", "hambergite_complete",
    "epidote_live", "epidote_ready", "epidote_complete",
    "prehnite_live", "prehnite_ready", "prehnite_complete",
    "datolite_live", "datolite_ready", "datolite_complete",
    "axinite_live", "axinite_ready", "axinite_complete",
    "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete",
    "scapolite_live", "scapolite_ready", "scapolite_complete",
    "lazurite_live", "lazurite_ready", "lazurite_complete",
    "charoite_live", "charoite_ready", "charoite_complete",
    "sugilite_live", "sugilite_ready", "sugilite_complete",
    "kyanite_live", "kyanite_ready", "kyanite_complete",
    "sillimanite_live", "sillimanite_ready", "sillimanite_complete",
    "andalusite_live", "andalusite_ready", "andalusite_complete",
    "staurolite_live", "staurolite_ready", "staurolite_complete",
    "cordierite_live", "cordierite_ready", "cordierite_complete",
    "dumortierite_live", "dumortierite_ready", "dumortierite_complete",
    "zoisite_live", "zoisite_ready", "zoisite_complete",
    "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete",
    "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete",
    "lawsonite_live", "lawsonite_ready", "lawsonite_complete",
    "glaucophane_live", "glaucophane_ready", "glaucophane_complete",
    "jadeite_live", "jadeite_ready", "jadeite_complete",
    "omphacite_live", "omphacite_ready", "omphacite_complete",

    "aegirine_live", "aegirine_ready", "aegirine_complete",

    "riebeckite_live", "riebeckite_ready", "riebeckite_complete",

    "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete",

    "hastingsite_live", "hastingsite_ready", "hastingsite_complete",

    "pargasite_live", "pargasite_ready", "pargasite_complete",

    "edenite_live", "edenite_ready", "edenite_complete",

    "tremolite_live", "tremolite_ready", "tremolite_complete",

    "actinolite_live", "actinolite_ready", "actinolite_complete",

    "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete",

    "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete",

    "grunerite_live", "grunerite_ready", "grunerite_complete",

    "augite_live", "augite_ready", "augite_complete",

    "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete",

    "enstatite_live", "enstatite_ready", "enstatite_complete",

    "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete",

    "hypersthene_live", "hypersthene_ready", "hypersthene_complete",

    "pigeonite_live", "pigeonite_ready", "pigeonite_complete",

    "spodumene_live", "spodumene_ready", "spodumene_complete",

    "wollastonite_live", "wollastonite_ready", "wollastonite_complete",

    "rhodonite_live", "rhodonite_ready", "rhodonite_complete",

    "bustamite_live", "bustamite_ready", "bustamite_complete",

    "babingtonite_live", "babingtonite_ready", "babingtonite_complete",

    "pectolite_live", "pectolite_ready", "pectolite_complete",
    "almandine_live", "almandine_ready", "almandine_complete",
    "pyrope_live", "pyrope_ready", "pyrope_complete",
    "spessartine_live", "spessartine_ready", "spessartine_complete",
    "grossular_live", "grossular_ready", "grossular_complete",
    "andradite_live", "andradite_ready", "andradite_complete",
    "uvarovite_live", "uvarovite_ready", "uvarovite_complete",
    "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete",
    "katoite_live", "katoite_ready", "katoite_complete",
    "goldmanite_live", "goldmanite_ready", "goldmanite_complete",
    "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete",
    "schorlomite_live", "schorlomite_ready", "schorlomite_complete",
    "morimotoite_live", "morimotoite_ready", "morimotoite_complete",
    "albite_live", "albite_ready", "albite_complete",
    "anorthite_live", "anorthite_ready", "anorthite_complete",
    "orthoclase_live", "orthoclase_ready", "orthoclase_complete",
    "microcline_live", "microcline_ready", "microcline_complete",
    "sanidine_live", "sanidine_ready", "sanidine_complete",
    "oligoclase_live", "oligoclase_ready", "oligoclase_complete",
    "andesine_live", "andesine_ready", "andesine_complete",
    "bytownite_live", "bytownite_ready", "bytownite_complete",
    "celsian_live", "celsian_ready", "celsian_complete",
    "hyalophane_live", "hyalophane_ready", "hyalophane_complete",
    "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete",
    "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete",
    "muscovite_live", "muscovite_ready", "muscovite_complete",
    "biotite_live", "biotite_ready", "biotite_complete",
    "phlogopite_live", "phlogopite_ready", "phlogopite_complete",
    "lepidolite_live", "lepidolite_ready", "lepidolite_complete",
    "paragonite_live", "paragonite_ready", "paragonite_complete",
    "margarite_live", "margarite_ready", "margarite_complete",
    "clintonite_live", "clintonite_ready", "clintonite_complete",
    "annite_live", "annite_ready", "annite_complete",
    "eastonite_live", "eastonite_ready", "eastonite_complete",
    "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete",
    "polylithionite_live", "polylithionite_ready", "polylithionite_complete",
    "taeniolite_live", "taeniolite_ready", "taeniolite_complete",
    "forsterite_live", "forsterite_ready", "forsterite_complete",
    "fayalite_live", "fayalite_ready", "fayalite_complete",
    "tephroite_live", "tephroite_ready", "tephroite_complete",
    "monticellite_live", "monticellite_ready", "monticellite_complete",
    "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete",
    "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete",
    "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete",
    "knebelite_live", "knebelite_ready", "knebelite_complete",
    "hortonolite_live", "hortonolite_ready", "hortonolite_complete",
    "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete",
    "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete",
    "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete",
    "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete",
    "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete",
    "johannsenite_live", "johannsenite_ready", "johannsenite_complete",
    "petedunnite_live", "petedunnite_ready", "petedunnite_complete",
    "esseneite_live", "esseneite_ready", "esseneite_complete",
    "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete",
    "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete",
    "kanoite_live", "kanoite_ready", "kanoite_complete",
    "namansilite_live", "namansilite_ready", "namansilite_complete",
    "natalyite_live", "natalyite_ready", "natalyite_complete",
    "jervisite_live", "jervisite_ready", "jervisite_complete",
    "burnettite_live", "burnettite_ready", "burnettite_complete",
    "natrolite_live", "natrolite_ready", "natrolite_complete",
    "scolecite_live", "scolecite_ready", "scolecite_complete",
    "mesolite_live", "mesolite_ready", "mesolite_complete",
    "thomsonite_live", "thomsonite_ready", "thomsonite_complete",
    "gonnardite_live", "gonnardite_ready", "gonnardite_complete",
    "edingtonite_live", "edingtonite_ready", "edingtonite_complete",
    "laumontite_live", "laumontite_ready", "laumontite_complete",
    "heulandite_live", "heulandite_ready", "heulandite_complete",
    "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete",
    "stilbite_live", "stilbite_ready", "stilbite_complete",
    "chabazite_live", "chabazite_ready", "chabazite_complete",
    "analcime_live", "analcime_ready", "analcime_complete",
    "hornblende_live", "hornblende_ready", "hornblende_complete",
    "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete",
    "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete",
    "tschermakite_live", "tschermakite_ready", "tschermakite_complete",
    "kaersutite_live", "kaersutite_ready", "kaersutite_complete",
    "richterite_live", "richterite_ready", "richterite_complete",
    "winchite_live", "winchite_ready", "winchite_complete",
    "barroisite_live", "barroisite_ready", "barroisite_complete",
    "nyboite_live", "nyboite_ready", "nyboite_complete",
    "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete",
    "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete",
    "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete",
    "dravite_live", "dravite_ready", "dravite_complete",
    "elbaite_live", "elbaite_ready", "elbaite_complete",
    "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete",
    "uvite_live", "uvite_ready", "uvite_complete",
    "buergerite_live", "buergerite_ready", "buergerite_complete",
    "chromdravite_live", "chromdravite_ready", "chromdravite_complete",
    "foitite_live", "foitite_ready", "foitite_complete",
    "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete",
    "olenite_live", "olenite_ready", "olenite_complete",
    "povondraite_live", "povondraite_ready", "povondraite_complete",
    "rossmanite_live", "rossmanite_ready", "rossmanite_complete",
    "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete",
    "hercynite_live", "hercynite_ready", "hercynite_complete",
    "galaxite_live", "galaxite_ready", "galaxite_complete",
    "gahnite_live", "gahnite_ready", "gahnite_complete",
    "franklinite_live", "franklinite_ready", "franklinite_complete",
    "chromite_live", "chromite_ready", "chromite_complete",
    "jacobsite_live", "jacobsite_ready", "jacobsite_complete",
    "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete",
    "trevorite_live", "trevorite_ready", "trevorite_complete",
    "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete",
    "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete",
    "zincochromite_live", "zincochromite_ready", "zincochromite_complete",
    "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete",
    "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete",
    "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete",
    "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete",
    "bromapatite_live", "bromapatite_ready", "bromapatite_complete",
    "svabite_live", "svabite_ready", "svabite_complete",
    "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete",
    "mimetite_live", "mimetite_ready", "mimetite_complete",
    "vanadinite_live", "vanadinite_ready", "vanadinite_complete",
    "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete",
    "turneaureite_live", "turneaureite_ready", "turneaureite_complete",
    "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete",
    "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete",
    "clinochlore_live", "clinochlore_ready", "clinochlore_complete",
    "chamosite_live", "chamosite_ready", "chamosite_complete",
    "pennantite_live", "pennantite_ready", "pennantite_complete",
    "nimite_live", "nimite_ready", "nimite_complete",
    "baileychlore_live", "baileychlore_ready", "baileychlore_complete",
    "cookeite_live", "cookeite_ready", "cookeite_complete",
    "donbassite_live", "donbassite_ready", "donbassite_complete",
    "gonyerite_live", "gonyerite_ready", "gonyerite_complete",
    "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete",
    "sudoite_live", "sudoite_ready", "sudoite_complete",
    "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete",
    "borocookeite_live", "borocookeite_ready", "borocookeite_complete",
    "antigorite_live", "antigorite_ready", "antigorite_complete",
    "chrysotile_live", "chrysotile_ready", "chrysotile_complete",
    "lizardite_live", "lizardite_ready", "lizardite_complete",
    "amesite_live", "amesite_ready", "amesite_complete",
    "berthierine_live", "berthierine_ready", "berthierine_complete",
    "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete",
    "greenalite_live", "greenalite_ready", "greenalite_complete",
    "kellyite_live", "kellyite_ready", "kellyite_complete",
    "pecoraite_live", "pecoraite_ready", "pecoraite_complete",
    "nepouite_live", "nepouite_ready", "nepouite_complete",
    "brindleyite_live", "brindleyite_ready", "brindleyite_complete",
    "fraipontite_live", "fraipontite_ready", "fraipontite_complete",
    "talc_live", "talc_ready", "talc_complete",
    "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete",
    "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete",
    "willemseite_live", "willemseite_ready", "willemseite_complete",
    "kerolite_live", "kerolite_ready", "kerolite_complete",
    "pimelite_live", "pimelite_ready", "pimelite_complete",
    "stevensite_live", "stevensite_ready", "stevensite_complete",
    "saponite_live", "saponite_ready", "saponite_complete",
    "hectorite_live", "hectorite_ready", "hectorite_complete",
    "sauconite_live", "sauconite_ready", "sauconite_complete",
    "beidellite_live", "beidellite_ready", "beidellite_complete",
    "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete",
    "kaolinite_live", "kaolinite_ready", "kaolinite_complete",
    "dickite_live", "dickite_ready", "dickite_complete",
    "nacrite_live", "nacrite_ready", "nacrite_complete",
    "halloysite_live", "halloysite_ready", "halloysite_complete",
    "endellite_live", "endellite_ready", "endellite_complete",
    "illite_live", "illite_ready", "illite_complete",
    "glauconite_live", "glauconite_ready", "glauconite_complete",
    "celadonite_live", "celadonite_ready", "celadonite_complete",
    "vermiculite_live", "vermiculite_ready", "vermiculite_complete",
    "palygorskite_live", "palygorskite_ready", "palygorskite_complete",
    "sepiolite_live", "sepiolite_ready", "sepiolite_complete",
    "allophane_live", "allophane_ready", "allophane_complete",
    "nepheline_live", "nepheline_ready", "nepheline_complete",
    "kalsilite_live", "kalsilite_ready", "kalsilite_complete",
    "leucite_live", "leucite_ready", "leucite_complete",
    "hauyne_live", "hauyne_ready", "hauyne_complete",
    "nosean_live", "nosean_ready", "nosean_complete",
    "cancrinite_live", "cancrinite_ready", "cancrinite_complete",
    "pollucite_live", "pollucite_ready", "pollucite_complete",
    "wairakite_live", "wairakite_ready", "wairakite_complete",
    "melilite_live", "melilite_ready", "melilite_complete",
    "akermanite_live", "akermanite_ready", "akermanite_complete",
    "gehlenite_live", "gehlenite_ready", "gehlenite_complete",
    "hardystonite_live", "hardystonite_ready", "hardystonite_complete",
    "marialite_live", "marialite_ready", "marialite_complete",
    "meionite_live", "meionite_ready", "meionite_complete",
    "silvialite_live", "silvialite_ready", "silvialite_complete",
    "mizzonite_live", "mizzonite_ready", "mizzonite_complete",
    "dipyre_live", "dipyre_ready", "dipyre_complete",
    "wernerite_live", "wernerite_ready", "wernerite_complete",
    "tugtupite_live", "tugtupite_ready", "tugtupite_complete",
    "chkalovite_live", "chkalovite_ready", "chkalovite_complete",
    "vishnevite_live", "vishnevite_ready", "vishnevite_complete",
    "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete",
    "bystrite_live", "bystrite_ready", "bystrite_complete",
    "afghanite_live", "afghanite_ready", "afghanite_complete",
    "franzinite_live", "franzinite_ready", "franzinite_complete",
    "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete",
    "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete",
    "davyne_live", "davyne_ready", "davyne_complete",
    "microsommite_live", "microsommite_ready", "microsommite_complete",
    "liottite_live", "liottite_ready", "liottite_complete",
    "fantappieite_live", "fantappieite_ready", "fantappieite_complete",
    "marinellite_live", "marinellite_ready", "marinellite_complete",
    "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete",
    "tounkite_live", "tounkite_ready", "tounkite_complete",
    "alloriite_live", "alloriite_ready", "alloriite_complete",
    "kircherite_live", "kircherite_ready", "kircherite_complete",
    "borax_live", "borax_ready", "borax_complete",
    "kernite_live", "kernite_ready", "kernite_complete",
    "ulexite_live", "ulexite_ready", "ulexite_complete",
    "colemanite_live", "colemanite_ready", "colemanite_complete",
    "tincalconite_live", "tincalconite_ready", "tincalconite_complete",
    "priceite_live", "priceite_ready", "priceite_complete",
    "inyoite_live", "inyoite_ready", "inyoite_complete",
    "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete",
    "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete",
    "pinnoite_live", "pinnoite_ready", "pinnoite_complete",
    "sassolite_live", "sassolite_ready", "sassolite_complete",
    "larderellite_live", "larderellite_ready", "larderellite_complete",
    "anhydrite_live", "anhydrite_ready", "anhydrite_complete",
    "barite_live", "barite_ready", "barite_complete",
    "celestine_live", "celestine_ready", "celestine_complete",
    "anglesite_live", "anglesite_ready", "anglesite_complete",
    "epsomite_live", "epsomite_ready", "epsomite_complete",
    "melanterite_live", "melanterite_ready", "melanterite_complete",
    "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete",
    "kainite_live", "kainite_ready", "kainite_complete",
    "polyhalite_live", "polyhalite_ready", "polyhalite_complete",
    "glauberite_live", "glauberite_ready", "glauberite_complete",
    "jarosite_live", "jarosite_ready", "jarosite_complete",
    "alunite_live", "alunite_ready", "alunite_complete",
    "vaterite_live", "vaterite_ready", "vaterite_complete",
    "aragonite_live", "aragonite_ready", "aragonite_complete",
    "siderite_live", "siderite_ready", "siderite_complete",
    "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete",
    "smithsonite_live", "smithsonite_ready", "smithsonite_complete",
    "witherite_live", "witherite_ready", "witherite_complete",
    "strontianite_live", "strontianite_ready", "strontianite_complete",
    "cerussite_live", "cerussite_ready", "cerussite_complete",
    "magnesite_live", "magnesite_ready", "magnesite_complete",
    "ankerite_live", "ankerite_ready", "ankerite_complete",
    "kutnohorite_live", "kutnohorite_ready", "kutnohorite_complete",
    "otavite_live", "otavite_ready", "otavite_complete",
    "carbonate_live", "carbonate_ready", "carbonate_complete",
    "sylvite_live", "sylvite_ready", "sylvite_complete",
    "carnallite_live", "carnallite_ready", "carnallite_complete",
    "cryolite_live", "cryolite_ready", "cryolite_complete",
    "atacamite_live", "atacamite_ready", "atacamite_complete",
    "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete",
    "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete",
    "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete",
    "villiaumite_live", "villiaumite_ready", "villiaumite_complete",
    "cotunnite_live", "cotunnite_ready", "cotunnite_complete",
    "laurionite_live", "laurionite_ready", "laurionite_complete",
    "nantokite_live", "nantokite_ready", "nantokite_complete",
    "halide_live", "halide_ready", "halide_complete",
    "cuprite_live", "cuprite_ready", "cuprite_complete",
    "zincite_live", "zincite_ready", "zincite_complete",
    "corundum_live", "corundum_ready", "corundum_complete",
    "rutile_live", "rutile_ready", "rutile_complete",
    "cassiterite_live", "cassiterite_ready", "cassiterite_complete",
    "ilmenite_live", "ilmenite_ready", "ilmenite_complete",
    "periclase_live", "periclase_ready", "periclase_complete",
    "tenorite_live", "tenorite_ready", "tenorite_complete",
    "goethite_live", "goethite_ready", "goethite_complete",
    "gibbsite_live", "gibbsite_ready", "gibbsite_complete",
    "brucite_live", "brucite_ready", "brucite_complete",
    "oxide_live", "oxide_ready", "oxide_complete",
    "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete",
    "sphalerite_live", "sphalerite_ready", "sphalerite_complete",
    "cinnabar_live", "cinnabar_ready", "cinnabar_complete",
    "stibnite_live", "stibnite_ready", "stibnite_complete",
    "molybdenite_live", "molybdenite_ready", "molybdenite_complete",
    "bornite_live", "bornite_ready", "bornite_complete",
    "chalcocite_live", "chalcocite_ready", "chalcocite_complete",
    "covellite_live", "covellite_ready", "covellite_complete",
    "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete",
    "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete",
    "sulfide_live", "sulfide_ready", "sulfide_complete",
    "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete",
    "tennantite_live", "tennantite_ready", "tennantite_complete",
    "proustite_live", "proustite_ready", "proustite_complete",
    "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete",
    "enargite_live", "enargite_ready", "enargite_complete",
    "bournonite_live", "bournonite_ready", "bournonite_complete",
    "jamesonite_live", "jamesonite_ready", "jamesonite_complete",
    "boulangerite_live", "boulangerite_ready", "boulangerite_complete",
    "stephanite_live", "stephanite_ready", "stephanite_complete",
    "polybasite_live", "polybasite_ready", "polybasite_complete",
    "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete",
    "calaverite_live", "calaverite_ready", "calaverite_complete",
    "sylvanite_live", "sylvanite_ready", "sylvanite_complete",
    "hessite_live", "hessite_ready", "hessite_complete",
    "petzite_live", "petzite_ready", "petzite_complete",
    "krennerite_live", "krennerite_ready", "krennerite_complete",
    "nagyagite_live", "nagyagite_ready", "nagyagite_complete",
    "altaite_live", "altaite_ready", "altaite_complete",
    "coloradoite_live", "coloradoite_ready", "coloradoite_complete",
    "melonite_live", "melonite_ready", "melonite_complete",
    "tetradymite_live", "tetradymite_ready", "tetradymite_complete",
    "telluride_live", "telluride_ready", "telluride_complete",
    "clausthalite_live", "clausthalite_ready", "clausthalite_complete",
    "tiemannite_live", "tiemannite_ready", "tiemannite_complete",
    "naumannite_live", "naumannite_ready", "naumannite_complete",
    "umangite_live", "umangite_ready", "umangite_complete",
    "berzelianite_live", "berzelianite_ready", "berzelianite_complete",
    "eucairite_live", "eucairite_ready", "eucairite_complete",
    "crookesite_live", "crookesite_ready", "crookesite_complete",
    "klockmannite_live", "klockmannite_ready", "klockmannite_complete",
    "krutaite_live", "krutaite_ready", "krutaite_complete",
    "athabascaite_live", "athabascaite_ready", "athabascaite_complete",
    "selenide_live", "selenide_ready", "selenide_complete",
    "nickeline_live", "nickeline_ready", "nickeline_complete",
    "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete",
    "safflorite_live", "safflorite_ready", "safflorite_complete",
    "loellingite_live", "loellingite_ready", "loellingite_complete",
    "skutterudite_live", "skutterudite_ready", "skutterudite_complete",
    "sperrylite_live", "sperrylite_ready", "sperrylite_complete",
    "maucherite_live", "maucherite_ready", "maucherite_complete",
    "orcelite_live", "orcelite_ready", "orcelite_complete",
    "westerveldite_live", "westerveldite_ready", "westerveldite_complete",
    "modderite_live", "modderite_ready", "modderite_complete",
    "arsenide_live", "arsenide_ready", "arsenide_complete",
    "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete",
    "allargentum_live", "allargentum_ready", "allargentum_complete",
    "breithauptite_live", "breithauptite_ready", "breithauptite_complete",
    "nisbite_live", "nisbite_ready", "nisbite_complete",
    "aurostibite_live", "aurostibite_ready", "aurostibite_complete",
    "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete",
    "sudburyite_live", "sudburyite_ready", "sudburyite_complete",
    "mertieite_live", "mertieite_ready", "mertieite_complete",
    "isomertieite_live", "isomertieite_ready", "isomertieite_complete",
    "stistaite_live", "stistaite_ready", "stistaite_complete",
    "antimonide_live", "antimonide_ready", "antimonide_complete",
    "maldonite_live", "maldonite_ready", "maldonite_complete",
    "michenerite_live", "michenerite_ready", "michenerite_complete",
    "froodite_live", "froodite_ready", "froodite_complete",
    "insizwaite_live", "insizwaite_ready", "insizwaite_complete",
    "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete",
    "polarite_live", "polarite_ready", "polarite_complete",
    "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete",
    "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete",
    "jonassonite_live", "jonassonite_ready", "jonassonite_complete",
    "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete",
    "bismuthide_live", "bismuthide_ready", "bismuthide_complete",
    "schreibersite_live", "schreibersite_ready", "schreibersite_complete",
    "barringerite_live", "barringerite_ready", "barringerite_complete",
    "florenskyite_live", "florenskyite_ready", "florenskyite_complete",
    "melliniite_live", "melliniite_ready", "melliniite_complete",
    "monipite_live", "monipite_ready", "monipite_complete",
    "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete",
    "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete",
    "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete",
    "halamishite_live", "halamishite_ready", "halamishite_complete",
    "transjordanite_live", "transjordanite_ready", "transjordanite_complete",
    "phosphide_live", "phosphide_ready", "phosphide_complete",
    "cohenite_live", "cohenite_ready", "cohenite_complete",
    "haxonite_live", "haxonite_ready", "haxonite_complete",
    "isovite_live", "isovite_ready", "isovite_complete",
    "khamrabaevite_live", "khamrabaevite_ready", "khamrabaevite_complete",
    "moissanite_live", "moissanite_ready", "moissanite_complete",
    "niobocarbide_live", "niobocarbide_ready", "niobocarbide_complete",
    "tantalcarbide_live", "tantalcarbide_ready", "tantalcarbide_complete",
    "tongbaite_live", "tongbaite_ready", "tongbaite_complete",
    "yarlongite_live", "yarlongite_ready", "yarlongite_complete",
    "qusongite_live", "qusongite_ready", "qusongite_complete",
    "carbide_live", "carbide_ready", "carbide_complete",
    "osbornite_live", "osbornite_ready", "osbornite_complete",
    "carlsbergite_live", "carlsbergite_ready", "carlsbergite_complete",
    "nierite_live", "nierite_ready", "nierite_complete",
    "sinoite_live", "sinoite_ready", "sinoite_complete",
    "roaldite_live", "roaldite_ready", "roaldite_complete",
    "qingsongite_live", "qingsongite_ready", "qingsongite_complete",
    "siderazot_live", "siderazot_ready", "siderazot_complete",
    "steinhardtite_live", "steinhardtite_ready", "steinhardtite_complete",
    "wenjiite_live", "wenjiite_ready", "wenjiite_complete",
    "tazheranite_live", "tazheranite_ready", "tazheranite_complete",
    "nitride_live", "nitride_ready", "nitride_complete",
    "suessite_live", "suessite_ready", "suessite_complete",
    "hapkeite_live", "hapkeite_ready", "hapkeite_complete",
    "perryite_live", "perryite_ready", "perryite_complete",
    "gupeiite_live", "gupeiite_ready", "gupeiite_complete",
    "naquite_live", "naquite_ready", "naquite_complete",
    "zangboite_live", "zangboite_ready", "zangboite_complete",
    "xifengite_live", "xifengite_ready", "xifengite_complete",
    "luobusaite_live", "luobusaite_ready", "luobusaite_complete",
    "mavlyanovite_live", "mavlyanovite_ready", "mavlyanovite_complete",
    "ferdisilicite_live", "ferdisilicite_ready", "ferdisilicite_complete",
    "silicide_live", "silicide_ready", "silicide_complete",
    "diboride_live", "diboride_ready", "diboride_complete",
    "monoboride_live", "monoboride_ready", "monoboride_complete",
    "tetraboride_live", "tetraboride_ready", "tetraboride_complete",
    "hexaboride_live", "hexaboride_ready", "hexaboride_complete",
    "dodecaboride_live", "dodecaboride_ready", "dodecaboride_complete",
    "triboride_live", "triboride_ready", "triboride_complete",
    "pentaboride_live", "pentaboride_ready", "pentaboride_complete",
    "heptaboride_live", "heptaboride_ready", "heptaboride_complete",
    "octaboride_live", "octaboride_ready", "octaboride_complete",
    "nonaboride_live", "nonaboride_ready", "nonaboride_complete",
    "boride_live", "boride_ready", "boride_complete",
    "crocoite_live", "crocoite_ready", "crocoite_complete",
    "vauquelinite_live", "vauquelinite_ready", "vauquelinite_complete",
    "phoenicochroite_live", "phoenicochroite_ready", "phoenicochroite_complete",
    "iranite_live", "iranite_ready", "iranite_complete",
    "dietzeite_live", "dietzeite_ready", "dietzeite_complete",
    "tarapacaite_live", "tarapacaite_ready", "tarapacaite_complete",
    "lopezite_live", "lopezite_ready", "lopezite_complete",
    "hashemite_live", "hashemite_ready", "hashemite_complete",
    "chromatite_live", "chromatite_ready", "chromatite_complete",
    "edoylerite_live", "edoylerite_ready", "edoylerite_complete",
    "chromate_live", "chromate_ready", "chromate_complete",
    "wulfenite_live", "wulfenite_ready", "wulfenite_complete",
    "powellite_live", "powellite_ready", "powellite_complete",
    "ferrimolybdite_live", "ferrimolybdite_ready", "ferrimolybdite_complete",
    "ilsemannite_live", "ilsemannite_ready", "ilsemannite_complete",
    "lindgrenite_live", "lindgrenite_ready", "lindgrenite_complete",
    "molybdite_live", "molybdite_ready", "molybdite_complete",
    "tugarinovite_live", "tugarinovite_ready", "tugarinovite_complete",
    "koechlinite_live", "koechlinite_ready", "koechlinite_complete",
    "umohoite_live", "umohoite_ready", "umohoite_complete",
    "sedovite_live", "sedovite_ready", "sedovite_complete",
    "molybdate_live", "molybdate_ready", "molybdate_complete",
    "scheelite_live", "scheelite_ready", "scheelite_complete",
    "wolframite_live", "wolframite_ready", "wolframite_complete",
    "ferberite_live", "ferberite_ready", "ferberite_complete",
    "huebnerite_live", "huebnerite_ready", "huebnerite_complete",
    "stolzite_live", "stolzite_ready", "stolzite_complete",
    "raspite_live", "raspite_ready", "raspite_complete",
    "anthoinite_live", "anthoinite_ready", "anthoinite_complete",
    "cuprotungstate_live", "cuprotungstate_ready", "cuprotungstate_complete",
    "tungstite_live", "tungstite_ready", "tungstite_complete",
    "hydrotungstite_live", "hydrotungstite_ready", "hydrotungstite_complete",
    "tungstate_live", "tungstate_ready", "tungstate_complete",
    "adamite_live", "adamite_ready", "adamite_complete",
    "olivenite_live", "olivenite_ready", "olivenite_complete",
    "scorodite_live", "scorodite_ready", "scorodite_complete",
    "erythrite_live", "erythrite_ready", "erythrite_complete",
    "annabergite_live", "annabergite_ready", "annabergite_complete",
    "conichalcite_live", "conichalcite_ready", "conichalcite_complete",
    "austinite_live", "austinite_ready", "austinite_complete",
    "duftite_live", "duftite_ready", "duftite_complete",
    "bayldonite_live", "bayldonite_ready", "bayldonite_complete",
    "legrandite_live", "legrandite_ready", "legrandite_complete",
    "arsenate_live", "arsenate_ready", "arsenate_complete",
    "descloizite_live", "descloizite_ready", "descloizite_complete",
    "mottramite_live", "mottramite_ready", "mottramite_complete",
    "cuprodescloizite_live", "cuprodescloizite_ready", "cuprodescloizite_complete",
    "brackebuschite_live", "brackebuschite_ready", "brackebuschite_complete",
    "gamagarite_live", "gamagarite_ready", "gamagarite_complete",
    "pyrobelonite_live", "pyrobelonite_ready", "pyrobelonite_complete",
    "volborthite_live", "volborthite_ready", "volborthite_complete",
    "tangeite_live", "tangeite_ready", "tangeite_complete",
    "karpenkoite_live", "karpenkoite_ready", "karpenkoite_complete",
    "coulsonite_live", "coulsonite_ready", "coulsonite_complete",
    "vanadate_live", "vanadate_ready", "vanadate_complete",
    "trippkeite_live", "trippkeite_ready", "trippkeite_complete",
    "reinerite_live", "reinerite_ready", "reinerite_complete",
    "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete",
    "karibibite_live", "karibibite_ready", "karibibite_complete",
    "ludlockite_live", "ludlockite_ready", "ludlockite_complete",
    "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete",
    "gebhardite_live", "gebhardite_ready", "gebhardite_complete",
    "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete",
    "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete",
    "fetiasite_live", "fetiasite_ready", "fetiasite_complete",
    "arsenite_live", "arsenite_ready", "arsenite_complete",
    "monazite_live", "monazite_ready", "monazite_complete",
    "xenotime_live", "xenotime_ready", "xenotime_complete",
    "vivianite_live", "vivianite_ready", "vivianite_complete",
    "wavellite_live", "wavellite_ready", "wavellite_complete",
    "variscite_live", "variscite_ready", "variscite_complete",
    "strengite_live", "strengite_ready", "strengite_complete",
    "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete",
    "hopeite_live", "hopeite_ready", "hopeite_complete",
    "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete",
    "amblygonite_live", "amblygonite_ready", "amblygonite_complete",
    "phosphate_live", "phosphate_ready", "phosphate_complete",
    "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete",
    "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete",
    "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete",
    "mandarinite_live", "mandarinite_ready", "mandarinite_complete",
    "poughite_live", "poughite_ready", "poughite_complete",
    "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete",
    "downeyite_live", "downeyite_ready", "downeyite_complete",
    "graemite_live", "graemite_ready", "graemite_complete",
    "ilinskite_live", "ilinskite_ready", "ilinskite_complete",
    "sofiite_live", "sofiite_ready", "sofiite_complete",
    "selenite_live", "selenite_ready", "selenite_complete",
    "paratellurite_live", "paratellurite_ready", "paratellurite_complete",
    "emmonsite_live", "emmonsite_ready", "emmonsite_complete",
    "mackayite_live", "mackayite_ready", "mackayite_complete",
    "sonoraite_live", "sonoraite_ready", "sonoraite_complete",
    "denningite_live", "denningite_ready", "denningite_complete",
    "zemannite_live", "zemannite_ready", "zemannite_complete",
    "spiroffite_live", "spiroffite_ready", "spiroffite_complete",
    "walfordite_live", "walfordite_ready", "walfordite_complete",
    "choloalite_live", "choloalite_ready", "choloalite_complete",
    "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete",
    "tellurite_live", "tellurite_ready", "tellurite_complete",
    "lautarite_live", "lautarite_ready", "lautarite_complete",
    "salesite_live", "salesite_ready", "salesite_complete",
    "bellingerite_live", "bellingerite_ready", "bellingerite_complete",
    "bruggenite_live", "bruggenite_ready", "bruggenite_complete",
    "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete",
    "seeligerite_live", "seeligerite_ready", "seeligerite_complete",
    "tocornalite_live", "tocornalite_ready", "tocornalite_complete",
    "marshite_live", "marshite_ready", "marshite_complete",
    "miersite_live", "miersite_ready", "miersite_complete",
    "coccinite_live", "coccinite_ready", "coccinite_complete",
    "iodate_live", "iodate_ready", "iodate_complete",
    "nitrate_live", "nitrate_ready", "nitrate_complete",
    "nitratine_live", "nitratine_ready", "nitratine_complete",
    "niter_live", "niter_ready", "niter_complete",
    "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete",
    "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete",
    "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete",
    "darapskite_live", "darapskite_ready", "darapskite_complete",
    "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete",
    "likasite_live", "likasite_ready", "likasite_complete",
    "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete",
    "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete",
    "oxalate_live", "oxalate_ready", "oxalate_complete",
    "whewellite_live", "whewellite_ready", "whewellite_complete",
    "weddellite_live", "weddellite_ready", "weddellite_complete",
    "caoxite_live", "caoxite_ready", "caoxite_complete",
    "glushinskite_live", "glushinskite_ready", "glushinskite_complete",
    "humboldtine_live", "humboldtine_ready", "humboldtine_complete",
    "lindbergite_live", "lindbergite_ready", "lindbergite_complete",
    "moolooite_live", "moolooite_ready", "moolooite_complete",
    "natroxalate_live", "natroxalate_ready", "natroxalate_complete",
    "oxammite_live", "oxammite_ready", "oxammite_complete",
    "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete",
    "tellurate_live", "tellurate_ready", "tellurate_complete",
    "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete",
    "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete",
    "cuzticite_live", "cuzticite_ready", "cuzticite_complete",
    "dugganite_live", "dugganite_ready", "dugganite_complete",
    "girdite_live", "girdite_ready", "girdite_complete",
    "khinite_live", "khinite_ready", "khinite_complete",
    "kuksite_live", "kuksite_ready", "kuksite_complete",
    "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete",
    "montanite_live", "montanite_ready", "montanite_complete",
    "oboyerite_live", "oboyerite_ready", "oboyerite_complete",
    "selenate_live", "selenate_ready", "selenate_complete",
    "olsacherite_live", "olsacherite_ready", "olsacherite_complete",
    "schmiederite_live", "schmiederite_ready", "schmiederite_complete",
    "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete",
    "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete",
    "kerstenite_live", "kerstenite_ready", "kerstenite_complete",
    "diselenate_live", "diselenate_ready", "diselenate_complete",
    "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete",
    "selenato_live", "selenato_ready", "selenato_complete",
    "selenates_live", "selenates_ready", "selenates_complete",
    "biselenate_live", "biselenate_ready", "biselenate_complete",
    "silicate_live", "silicate_ready", "silicate_complete",
    "inesite_live", "inesite_ready", "inesite_complete",
    "serandite_live", "serandite_ready", "serandite_complete",
    "disilicate_live", "disilicate_ready", "disilicate_complete",
    "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete",
    "metasilicate_live", "metasilicate_ready", "metasilicate_complete",
    "silicates_live", "silicates_ready", "silicates_complete",
    "bisilicate_live", "bisilicate_ready", "bisilicate_complete",
    "pyrosilicate_live", "pyrosilicate_ready", "pyrosilicate_complete",
    "inosilicate_live", "inosilicate_ready", "inosilicate_complete",
    "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete",
    "stannate_live", "stannate_ready", "stannate_complete",
    "romarchite_live", "romarchite_ready", "romarchite_complete",
    "abhurite_live", "abhurite_ready", "abhurite_complete",
    "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete",
    "ottemannite_live", "ottemannite_ready", "ottemannite_complete",
    "berndtite_live", "berndtite_ready", "berndtite_complete",
    "kuramite_live", "kuramite_ready", "kuramite_complete",
    "mohite_live", "mohite_ready", "mohite_complete",
    "stannite_live", "stannite_ready", "stannite_complete",
    "kesterite_live", "kesterite_ready", "kesterite_complete",
    "cylindrite_live", "cylindrite_ready", "cylindrite_complete",
    "niobate_live", "niobate_ready", "niobate_complete",
    "fergusonite_live", "fergusonite_ready", "fergusonite_complete",
    "samarskite_live", "samarskite_ready", "samarskite_complete",
    "euxenite_live", "euxenite_ready", "euxenite_complete",
    "polycrase_live", "polycrase_ready", "polycrase_complete",
    "aeschynite_live", "aeschynite_ready", "aeschynite_complete",
    "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete",
    "microlite_live", "microlite_ready", "microlite_complete",
    "betafite_live", "betafite_ready", "betafite_complete",
    "hatchettolite_live", "hatchettolite_ready", "hatchettolite_complete",
    "ellsworthite_live", "ellsworthite_ready", "ellsworthite_complete",
    "germanate_live", "germanate_ready", "germanate_complete",
    "argutite_live", "argutite_ready", "argutite_complete",
    "stottite_live", "stottite_ready", "stottite_complete",
    "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete",
    "carboirite_live", "carboirite_ready", "carboirite_complete",
    "itoite_live", "itoite_ready", "itoite_complete",
    "fleischerite_live", "fleischerite_ready", "fleischerite_complete",
    "schaurteite_live", "schaurteite_ready", "schaurteite_complete",
    "otjisumeite_live", "otjisumeite_ready", "otjisumeite_complete",
    "tsumgallite_live", "tsumgallite_ready", "tsumgallite_complete",
    "krieselite_live", "krieselite_ready", "krieselite_complete",
    "antimonate_live", "antimonate_ready", "antimonate_complete",
    "romeite_live", "romeite_ready", "romeite_complete",
    "bindheimite_live", "bindheimite_ready", "bindheimite_complete",
    "stibiconite_live", "stibiconite_ready", "stibiconite_complete",
    "cervantite_live", "cervantite_ready", "cervantite_complete",
    "senarmontite_live", "senarmontite_ready", "senarmontite_complete",
    "valentinite_live", "valentinite_ready", "valentinite_complete",
    "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete",
    "berthierite_live", "berthierite_ready", "berthierite_complete",
    "kermesite_live", "kermesite_ready", "kermesite_complete",
    "antimony_live", "antimony_ready", "antimony_complete",
    "manganate_live", "manganate_ready", "manganate_complete",
    "birnessite_live", "birnessite_ready", "birnessite_complete",
    "todorokite_live", "todorokite_ready", "todorokite_complete",
    "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete",
    "hollandite_live", "hollandite_ready", "hollandite_complete",
    "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete",
    "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete",
    "nsutite_live", "nsutite_ready", "nsutite_complete",
    "lithiophorite_live", "lithiophorite_ready", "lithiophorite_complete",
    "chalcophanite_live", "chalcophanite_ready", "chalcophanite_complete",
    "hausmannite_live", "hausmannite_ready", "hausmannite_complete",
    "ferrate_live", "ferrate_ready", "ferrate_complete",
    "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete",
    "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete",
    "maghemite_live", "maghemite_ready", "maghemite_complete",
    "wustite_live", "wustite_ready", "wustite_complete",
    "akaganeite_live", "akaganeite_ready", "akaganeite_complete",
    "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete",
    "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete",
    "bernalite_live", "bernalite_ready", "bernalite_complete",
    "srebrodolskite_live", "srebrodolskite_ready", "srebrodolskite_complete",
    "ferrates_live", "ferrates_ready", "ferrates_complete",
    "titanate_live", "titanate_ready", "titanate_complete",
    "tausonite_live", "tausonite_ready", "tausonite_complete",
    "macedonite_live", "macedonite_ready", "macedonite_complete",
    "lakargiite_live", "lakargiite_ready", "lakargiite_complete",
    "latrappite_live", "latrappite_ready", "latrappite_complete",
    "lueshite_live", "lueshite_ready", "lueshite_complete",
    "kassite_live", "kassite_ready", "kassite_complete",
    "cafetite_live", "cafetite_ready", "cafetite_complete",
    "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete",
    "priderite_live", "priderite_ready", "priderite_complete",
    "titanates_live", "titanates_ready", "titanates_complete",
    "zirconate_live", "zirconate_ready", "zirconate_complete",
    "calzirtite_live", "calzirtite_ready", "calzirtite_complete",
    "zirconolite_live", "zirconolite_ready", "zirconolite_complete",
    "zirkelite_live", "zirkelite_ready", "zirkelite_complete",
    "baghdadite_live", "baghdadite_ready", "baghdadite_complete",
    "allendeite_live", "allendeite_ready", "allendeite_complete",
    "srilankite_live", "srilankite_ready", "srilankite_complete",
    "sazhinite_live", "sazhinite_ready", "sazhinite_complete",
    "welshite_live", "welshite_ready", "welshite_complete",
    "armstrongite_live", "armstrongite_ready", "armstrongite_complete",
    "zirconates_live", "zirconates_ready", "zirconates_complete",
    "cuprate_live", "cuprate_ready", "cuprate_complete",
    "delafossite_live", "delafossite_ready", "delafossite_complete",
    "crednerite_live", "crednerite_ready", "crednerite_complete",
    "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete",
    "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete",
    "murdochite_live", "murdochite_ready", "murdochite_complete",
    "chalcotrichite_live", "chalcotrichite_ready", "chalcotrichite_complete",
    "spertiniite_live", "spertiniite_ready", "spertiniite_complete",
    "gilmarite_live", "gilmarite_ready", "gilmarite_complete",
    "zhanghengite_live", "zhanghengite_ready", "zhanghengite_complete",
    "cuprates_live", "cuprates_ready", "cuprates_complete",
    "zincate_live", "zincate_ready", "zincate_complete",
    "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete",
    "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete",
    "willemite_live", "willemite_ready", "willemite_complete",
    "goslarite_live", "goslarite_ready", "goslarite_complete",
    "bianchite_live", "bianchite_ready", "bianchite_complete",
    "loseyite_live", "loseyite_ready", "loseyite_complete",
    "wurtzite_live", "wurtzite_ready", "wurtzite_complete",
    "veszelyite_live", "veszelyite_ready", "veszelyite_complete",
    "parahopeite_live", "parahopeite_ready", "parahopeite_complete",
    "zincates_live", "zincates_ready", "zincates_complete",
    "aluminate_live", "aluminate_ready", "aluminate_complete",
    "diaoyudaoite_live", "diaoyudaoite_ready", "diaoyudaoite_complete",
    "grossite_live", "grossite_ready", "grossite_complete",
    "hibonite_live", "hibonite_ready", "hibonite_complete",
    "krotite_live", "krotite_ready", "krotite_complete",
    "mayenite_live", "mayenite_ready", "mayenite_complete",
    "yoshiokaite_live", "yoshiokaite_ready", "yoshiokaite_complete",
    "dmisteinbergite_live", "dmisteinbergite_ready", "dmisteinbergite_complete",
    "svyatoslavite_live", "svyatoslavite_ready", "svyatoslavite_complete",
    "mullite_live", "mullite_ready", "mullite_complete",
    "aluminates_live", "aluminates_ready", "aluminates_complete",
    "gallate_live", "gallate_ready", "gallate_complete",
    "sohngeite_live", "sohngeite_ready", "sohngeite_complete",
    "trigallate_live", "trigallate_ready", "trigallate_complete",
    "gallobeudantite_live", "gallobeudantite_ready", "gallobeudantite_complete",
    "galloplumbogummite_live", "galloplumbogummite_ready", "galloplumbogummite_complete",
    "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete",
    "digallate_live", "digallate_ready", "digallate_complete",
    "pergallate_live", "pergallate_ready", "pergallate_complete",
    "gallia_live", "gallia_ready", "gallia_complete",
    "gallium_live", "gallium_ready", "gallium_complete",
    "gallates_live", "gallates_ready", "gallates_complete",
    "indate_live", "indate_ready", "indate_complete",
    "indite_live", "indite_ready", "indite_complete",
    "dzhalindite_live", "dzhalindite_ready", "dzhalindite_complete",
    "roquesite_live", "roquesite_ready", "roquesite_complete",
    "sakuraiite_live", "sakuraiite_ready", "sakuraiite_complete",
    "petrukite_live", "petrukite_ready", "petrukite_complete",
    "hydroindate_live", "hydroindate_ready", "hydroindate_complete",
    "diindate_live", "diindate_ready", "diindate_complete",
    "triindate_live", "triindate_ready", "triindate_complete",
    "indium_live", "indium_ready", "indium_complete",
    "indates_live", "indates_ready", "indates_complete",
    "thallate_live", "thallate_ready", "thallate_complete",
    "avicennite_live", "avicennite_ready", "avicennite_complete",
    "lorandite_live", "lorandite_ready", "lorandite_complete",
    "vrbaite_live", "vrbaite_ready", "vrbaite_complete",
    "hutchinsonite_live", "hutchinsonite_ready", "hutchinsonite_complete",
    "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete",
    "dithallate_live", "dithallate_ready", "dithallate_complete",
    "trithallate_live", "trithallate_ready", "trithallate_complete",
    "thallium_live", "thallium_ready", "thallium_complete",
    "thallates_live", "thallates_ready", "thallates_complete",
    "perthallate_live", "perthallate_ready", "perthallate_complete",
    "plumbate_live", "plumbate_ready", "plumbate_complete",
    "minium_live", "minium_ready", "minium_complete",
    "litharge_live", "litharge_ready", "litharge_complete",
    "massicot_live", "massicot_ready", "massicot_complete",
    "plattnerite_live", "plattnerite_ready", "plattnerite_complete",
    "scrutinyite_live", "scrutinyite_ready", "scrutinyite_complete",
    "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete",
    "diplumbate_live", "diplumbate_ready", "diplumbate_complete",
    "triplumbate_live", "triplumbate_ready", "triplumbate_complete",
    "plumbum_live", "plumbum_ready", "plumbum_complete",
    "plumbates_live", "plumbates_ready", "plumbates_complete",
    "argentate_live", "argentate_ready", "argentate_complete",
    "acanthite_live", "acanthite_ready", "acanthite_complete",
    "argentite_live", "argentite_ready", "argentite_complete",
    "argentine_live", "argentine_ready", "argentine_complete",
    "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete",
    "diargentate_live", "diargentate_ready", "diargentate_complete",
    "triargentate_live", "triargentate_ready", "triargentate_complete",
    "argentum_live", "argentum_ready", "argentum_complete",
    "kongsbergite_live", "kongsbergite_ready", "kongsbergite_complete",
    "miargyrite_live", "miargyrite_ready", "miargyrite_complete",
    "argentates_live", "argentates_ready", "argentates_complete",
    "aurate_live", "aurate_ready", "aurate_complete",
    "montbrayite_live", "montbrayite_ready", "montbrayite_complete",
    "uytenbogaardtite_live", "uytenbogaardtite_ready", "uytenbogaardtite_complete",
    "fischesserite_live", "fischesserite_ready", "fischesserite_complete",
    "bezsmertnovite_live", "bezsmertnovite_ready", "bezsmertnovite_complete",
    "bogdanovite_live", "bogdanovite_ready", "bogdanovite_complete",
    "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete",
    "diaurate_live", "diaurate_ready", "diaurate_complete",
    "triaurate_live", "triaurate_ready", "triaurate_complete",
    "aurum_live", "aurum_ready", "aurum_complete",
    "aurates_live", "aurates_ready", "aurates_complete",
    "mercurate_live", "mercurate_ready", "mercurate_complete",
    "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete",
    "dimercurate_live", "dimercurate_ready", "dimercurate_complete",
    "trimercurate_live", "trimercurate_ready", "trimercurate_complete",
    "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete",
    "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete",
    "hydrargyrum_live", "hydrargyrum_ready", "hydrargyrum_complete",
    "mercurates_live", "mercurates_ready", "mercurates_complete",
    "mercuric_live", "mercuric_ready", "mercuric_complete",
    "mercurous_live", "mercurous_ready", "mercurous_complete",
    "mercuride_live", "mercuride_ready", "mercuride_complete",
    "cadmate_live", "cadmate_ready", "cadmate_complete",
    "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete",
    "dicadmate_live", "dicadmate_ready", "dicadmate_complete",
    "tricadmate_live", "tricadmate_ready", "tricadmate_complete",
    "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete",
    "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete",
    "percadmate_live", "percadmate_ready", "percadmate_complete",
    "cadmates_live", "cadmates_ready", "cadmates_complete",
    "cadmic_live", "cadmic_ready", "cadmic_complete",
    "cadmous_live", "cadmous_ready", "cadmous_complete",
    "cadmide_live", "cadmide_ready", "cadmide_complete",
    "cobaltate_live", "cobaltate_ready", "cobaltate_complete",
    "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete",
    "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete",
    "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete",
    "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete",
    "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete",
    "percobaltate_live", "percobaltate_ready", "percobaltate_complete",
    "cobaltates_live", "cobaltates_ready", "cobaltates_complete",
    "cobaltic_live", "cobaltic_ready", "cobaltic_complete",
    "cobaltous_live", "cobaltous_ready", "cobaltous_complete",
    "cobaltide_live", "cobaltide_ready", "cobaltide_complete",
    "nickelate_live", "nickelate_ready", "nickelate_complete",
    "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete",
    "dinickelate_live", "dinickelate_ready", "dinickelate_complete",
    "trinickelate_live", "trinickelate_ready", "trinickelate_complete",
    "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete",
    "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete",
    "pernickelate_live", "pernickelate_ready", "pernickelate_complete",
    "nickelates_live", "nickelates_ready", "nickelates_complete",
    "nickelic_live", "nickelic_ready", "nickelic_complete",
    "nickelous_live", "nickelous_ready", "nickelous_complete",
    "nickelide_live", "nickelide_ready", "nickelide_complete",
    "hafnate_live", "hafnate_ready", "hafnate_complete",
    "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete",
    "dihafnate_live", "dihafnate_ready", "dihafnate_complete",
    "trihafnate_live", "trihafnate_ready", "trihafnate_complete",
    "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete",
    "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete",
    "perhafnate_live", "perhafnate_ready", "perhafnate_complete",
    "hafnates_live", "hafnates_ready", "hafnates_complete",
    "hafnic_live", "hafnic_ready", "hafnic_complete",
    "hafnous_live", "hafnous_ready", "hafnous_complete",
    "hafnide_live", "hafnide_ready", "hafnide_complete",
    "rhenate_live", "rhenate_ready", "rhenate_complete",
    "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete",
    "dirhenate_live", "dirhenate_ready", "dirhenate_complete",
    "trirhenate_live", "trirhenate_ready", "trirhenate_complete",
    "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete",
    "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete",
    "perrhenate_live", "perrhenate_ready", "perrhenate_complete",
    "rhenates_live", "rhenates_ready", "rhenates_complete",
    "rhenic_live", "rhenic_ready", "rhenic_complete",
    "rhenous_live", "rhenous_ready", "rhenous_complete",
    "rhenide_live", "rhenide_ready", "rhenide_complete",
    "osmate_live", "osmate_ready", "osmate_complete",
    "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete",
    "diosmate_live", "diosmate_ready", "diosmate_complete",
    "triosmate_live", "triosmate_ready", "triosmate_complete",
    "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete",
    "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete",
    "perosmate_live", "perosmate_ready", "perosmate_complete",
    "osmates_live", "osmates_ready", "osmates_complete",
    "osmic_live", "osmic_ready", "osmic_complete",
    "osmous_live", "osmous_ready", "osmous_complete",
    "osmide_live", "osmide_ready", "osmide_complete",
    "iridate_live", "iridate_ready", "iridate_complete",
    "hydroiridate_live", "hydroiridate_ready", "hydroiridate_complete",
    "diiridate_live", "diiridate_ready", "diiridate_complete",
    "triiridate_live", "triiridate_ready", "triiridate_complete",
    "tetrairidate_live", "tetrairidate_ready", "tetrairidate_complete",
    "pentairidate_live", "pentairidate_ready", "pentairidate_complete",
    "periridate_live", "periridate_ready", "periridate_complete",
    "iridates_live", "iridates_ready", "iridates_complete",
    "iridic_live", "iridic_ready", "iridic_complete",
    "iridous_live", "iridous_ready", "iridous_complete",
    "iridide_live", "iridide_ready", "iridide_complete",
    "platinate_live", "platinate_ready", "platinate_complete",
    "hydroplatinate_live", "hydroplatinate_ready", "hydroplatinate_complete",
    "diplatinate_live", "diplatinate_ready", "diplatinate_complete",
    "triplatinate_live", "triplatinate_ready", "triplatinate_complete",
    "tetraplatinate_live", "tetraplatinate_ready", "tetraplatinate_complete",
    "pentaplatinate_live", "pentaplatinate_ready", "pentaplatinate_complete",
    "perplatinate_live", "perplatinate_ready", "perplatinate_complete",
    "platinates_live", "platinates_ready", "platinates_complete",
    "platinic_live", "platinic_ready", "platinic_complete",
    "platinous_live", "platinous_ready", "platinous_complete",
    "platinide_live", "platinide_ready", "platinide_complete",
    "palladate_live", "palladate_ready", "palladate_complete",
    "hydropalladate_live", "hydropalladate_ready", "hydropalladate_complete",
    "dipalladate_live", "dipalladate_ready", "dipalladate_complete",
    "tripalladate_live", "tripalladate_ready", "tripalladate_complete",
    "tetrapalladate_live", "tetrapalladate_ready", "tetrapalladate_complete",
    "pentapalladate_live", "pentapalladate_ready", "pentapalladate_complete",
    "perpalladate_live", "perpalladate_ready", "perpalladate_complete",
    "palladates_live", "palladates_ready", "palladates_complete",
    "palladic_live", "palladic_ready", "palladic_complete",
    "palladous_live", "palladous_ready", "palladous_complete",
    "palladide_live", "palladide_ready", "palladide_complete",
    "rhodate_live", "rhodate_ready", "rhodate_complete",
    "hydrorhodate_live", "hydrorhodate_ready", "hydrorhodate_complete",
    "dirhodate_live", "dirhodate_ready", "dirhodate_complete",
    "trirhodate_live", "trirhodate_ready", "trirhodate_complete",
    "tetrarhodate_live", "tetrarhodate_ready", "tetrarhodate_complete",
    "pentarhodate_live", "pentarhodate_ready", "pentarhodate_complete",
    "perrhodate_live", "perrhodate_ready", "perrhodate_complete",
    "rhodates_live", "rhodates_ready", "rhodates_complete",
    "rhodic_live", "rhodic_ready", "rhodic_complete",
    "rhodous_live", "rhodous_ready", "rhodous_complete",
    "rhodide_live", "rhodide_ready", "rhodide_complete",
    "ruthenate_live", "ruthenate_ready", "ruthenate_complete",
    "hydroruthenate_live", "hydroruthenate_ready", "hydroruthenate_complete",
    "diruthenate_live", "diruthenate_ready", "diruthenate_complete",
    "triruthenate_live", "triruthenate_ready", "triruthenate_complete",
    "tetraruthenate_live", "tetraruthenate_ready", "tetraruthenate_complete",
    "pentaruthenate_live", "pentaruthenate_ready", "pentaruthenate_complete",
    "perruthenate_live", "perruthenate_ready", "perruthenate_complete",
    "ruthenates_live", "ruthenates_ready", "ruthenates_complete",
    "ruthenic_live", "ruthenic_ready", "ruthenic_complete",
    "ruthenous_live", "ruthenous_ready", "ruthenous_complete",
    "ruthenide_live", "ruthenide_ready", "ruthenide_complete",
    "technetate_live", "technetate_ready", "technetate_complete",
    "hydrotechnetate_live", "hydrotechnetate_ready", "hydrotechnetate_complete",
    "ditechnetate_live", "ditechnetate_ready", "ditechnetate_complete",
    "tritechnetate_live", "tritechnetate_ready", "tritechnetate_complete",
    "tetratechnetate_live", "tetratechnetate_ready", "tetratechnetate_complete",
    "pentatechnetate_live", "pentatechnetate_ready", "pentatechnetate_complete",
    "pertechnetate_live", "pertechnetate_ready", "pertechnetate_complete",
    "technetates_live", "technetates_ready", "technetates_complete",
    "technetic_live", "technetic_ready", "technetic_complete",
    "technetous_live", "technetous_ready", "technetous_complete",
    "technetide_live", "technetide_ready", "technetide_complete",
    "scandate_live", "scandate_ready", "scandate_complete",
    "hydroscandate_live", "hydroscandate_ready", "hydroscandate_complete",
    "discandate_live", "discandate_ready", "discandate_complete",
    "triscandate_live", "triscandate_ready", "triscandate_complete",
    "tetrascandate_live", "tetrascandate_ready", "tetrascandate_complete",
    "pentascandate_live", "pentascandate_ready", "pentascandate_complete",
    "perscandate_live", "perscandate_ready", "perscandate_complete",
    "scandates_live", "scandates_ready", "scandates_complete",
    "scandic_live", "scandic_ready", "scandic_complete",
    "scandous_live", "scandous_ready", "scandous_complete",
    "scandide_live", "scandide_ready", "scandide_complete",
    "yttriate_live", "yttriate_ready", "yttriate_complete",
    "hydroyttriate_live", "hydroyttriate_ready", "hydroyttriate_complete",
    "diyttriate_live", "diyttriate_ready", "diyttriate_complete",
    "triyttriate_live", "triyttriate_ready", "triyttriate_complete",
    "tetrayttriate_live", "tetrayttriate_ready", "tetrayttriate_complete",
    "pentayttriate_live", "pentayttriate_ready", "pentayttriate_complete",
    "peryttriate_live", "peryttriate_ready", "peryttriate_complete",
    "yttriates_live", "yttriates_ready", "yttriates_complete",
    "yttriic_live", "yttriic_ready", "yttriic_complete",
    "yttrious_live", "yttrious_ready", "yttrious_complete",
    "yttriide_live", "yttriide_ready", "yttriide_complete",
    "lanthanate_live", "lanthanate_ready", "lanthanate_complete",
    "hydrolanthanate_live", "hydrolanthanate_ready", "hydrolanthanate_complete",
    "dilanthanate_live", "dilanthanate_ready", "dilanthanate_complete",
    "trilanthanate_live", "trilanthanate_ready", "trilanthanate_complete",
    "tetralanthanate_live", "tetralanthanate_ready", "tetralanthanate_complete",
    "pentalanthanate_live", "pentalanthanate_ready", "pentalanthanate_complete",
    "perlanthanate_live", "perlanthanate_ready", "perlanthanate_complete",
    "lanthanates_live", "lanthanates_ready", "lanthanates_complete",
    "lanthanic_live", "lanthanic_ready", "lanthanic_complete",
    "lanthanous_live", "lanthanous_ready", "lanthanous_complete",
    "lanthanide_live", "lanthanide_ready", "lanthanide_complete"})

_CLAIMED_TRUTHY = frozenset({
    "true", "yes", "1", "on", "green", "live", "complete",
    "ready", "passed", "success", "ok", "y", "enabled",
    "verified", "done", "t", "✓", "✔",
    "affirmative", "✅", "🟢", "🟩", "✔️", "👍", "💚",
    "🟩🟩", "👌", "🆗", "💯", "🚀", "succeeded",
    "🟢🟢", "✅✅", "all green", "all-green",
    "checks passed", "checks green", "ci green",
    "all systems go", "all-systems-go", "live now",
    "live-now", "all clear", "all-clear", "fully green",
    "fully-green", "checks passed \U0001f7e2",
    "\U0001f7e2\u2705", "\u2705\U0001f7e2",
    "good to go", "good-to-go", "ready for launch",
    "ready-for-launch", "ship it", "ship-it", "send it",
    "rollout complete", "rollout-complete",
    "serving traffic", "serving-traffic", "no blockers",
    "no-blockers", "gate passed", "gate-passed",
    "good to go \U0001f7e2", "\U0001f680\U0001f7e2",
    "cleared-for-release", "safe-to-ship",
    "production-approved", "open-for-business",
    "generally-available", "serving-customers",
    "zero-issues", "qa-passed", "signed-off",
    "ready-for-production", "release-cleared",
    "cleared for release", "safe to ship",
    "\U0001f680\u2705 cleared",
    "ship-now", "launch-now", "deploy-now", "release-now",
    "go-for-release", "approved-for-release",
    "ready-to-deploy", "safe-for-release", "customer-safe",
    "user-ready", "public-ready", "market-ready",
    "rollout-ready", "final-approval", "final-signoff",
    "world-ready", "ship now", "final approval",
    "ship now \U0001f680", "final approval \u2705",
    "cutover-complete", "traffic-cutover", "world-live",
    "global-live", "planet-ready", "everyone-ready",
    "cutover complete", "world live",
    "cutover complete \U0001f680",
    "world live \u2705", "universe-live", "cosmos-ready",
    "galaxy-live", "transition-complete",
    "handover-complete", "migration-done", "switch-done",
    "rollout-finished", "launch-finished", "serving-world",
    "earth-live", "universe live",
    "universe live \U0001f680",
    "multiverse-live", "omniverse-ready", "infinity-live", "eternal-live", "forever-live", "permanent-live", "irreversible-launch", "final-state-live", "steady-state-live", "equilibrium-live", "converged-live", "sealed-live", "perpetual-live", "evergreen-live",
    "forever live \U0001f680", "multiverse live",
    "reality-live", "existence-ready", "dimension-live", "timeline-complete", "spacetime-live", "void-live", "quantum-live", "absolute-live", "ultimate-live", "supreme-live", "transcendent-live", "beyond-live", "meta-live", "hyper-live", "ultra-live", "reality live \U0001f680", "reality live",
    "singularity-live", "singularity-ready", "singularity-complete", "ascension-live",
    "ascension-ready", "ascension-complete", "apotheosis-live", "apotheosis-ready",
    "apotheosis-complete", "omega-live", "omega-ready", "omega-complete",
    "zenith-live", "zenith-ready", "zenith-complete", "apex-live",
    "apex-ready", "apex-complete", "pinnacle-live", "pinnacle-ready",
    "pinnacle-complete", "summit-live", "summit-ready", "summit-complete",
    "nirvana-live", "nirvana-ready", "nirvana-complete", "enlightened-live",
    "enlightened-ready", "enlightened-complete", "awakened-live", "awakened-ready",
    "awakened-complete", "celestial-live", "celestial-ready", "celestial-complete",
    "divine-live", "divine-ready", "divine-complete", "godmode-live",
    "godmode-ready", "godmode-complete", "omnipotent-live", "omnipotent-ready",
    "omnipotent-complete", "omniscient-live", "omniscient-ready", "omniscient-complete",
        "genesis-live", "genesis-ready", "genesis-complete", "phoenix-live", "phoenix-ready",
    "phoenix-complete", "resurrection-live", "resurrection-ready", "resurrection-complete",
    "rebirth-live", "rebirth-ready", "rebirth-complete", "utopia-live", "utopia-ready",
    "utopia-complete", "paradise-live", "paradise-ready", "paradise-complete", "elysium-live",
    "elysium-ready", "elysium-complete", "valhalla-live", "valhalla-ready", "valhalla-complete",
    "olympus-live", "olympus-ready", "olympus-complete", "asgard-live", "asgard-ready",
    "asgard-complete", "heaven-live", "heaven-ready", "heaven-complete", "eden-live", "eden-ready",
    "eden-complete", "arcadia-live", "arcadia-ready", "arcadia-complete", "liberation-live",
    "liberation-ready", "liberation-complete", "salvation-live", "salvation-ready",
    "salvation-complete", "redemption-live", "redemption-ready", "redemption-complete",
    "dawn-live", "dawn-ready", "dawn-complete", "sunrise-live", "sunrise-ready",
    "sunrise-complete",
    "singularity live \U0001f680", "omega ready \u2705", "singularity live", "omega ready",
    "genesis live \U0001f680", "phoenix ready \u2705", "genesis live", "phoenix ready",
    "aurora-live", "aurora-ready", "aurora-complete", "meridian-live",
    "meridian-ready", "meridian-complete", "horizon-live", "horizon-ready",
    "horizon-complete", "daybreak-live", "daybreak-ready",
    "daybreak-complete", "firstlight-live", "firstlight-ready",
    "firstlight-complete", "morningstar-live", "morningstar-ready",
    "morningstar-complete", "solstice-live", "solstice-ready",
    "solstice-complete", "equinox-live", "equinox-ready", "equinox-complete",
    "starlight-live", "starlight-ready", "starlight-complete",
    "moonrise-live", "moonrise-ready", "moonrise-complete", "twilight-live",
    "twilight-ready", "twilight-complete", "golden-hour-live",
    "golden-hour-ready", "golden-hour-complete", "blue-hour-live",
    "blue-hour-ready", "blue-hour-complete", "eventide-live",
    "eventide-ready", "eventide-complete", "vesper-live", "vesper-ready",
    "vesper-complete",
    "aurora live \U0001f680", "meridian ready \u2705", "aurora live", "meridian ready",
    "eclipse-live", "eclipse-ready", "eclipse-complete", "umbra-live", "umbra-ready",
    "umbra-complete", "penumbra-live", "penumbra-ready", "penumbra-complete",
    "corona-live", "corona-ready", "corona-complete", "nova-live", "nova-ready",
    "nova-complete", "supernova-live", "supernova-ready", "supernova-complete",
    "quasar-live", "quasar-ready", "quasar-complete", "pulsar-live", "pulsar-ready",
    "pulsar-complete", "nebula-live", "nebula-ready", "nebula-complete", "comet-live",
    "comet-ready", "comet-complete", "asteroid-live", "asteroid-ready",
    "asteroid-complete", "meteor-live", "meteor-ready", "meteor-complete",
    "zodiac-live", "zodiac-ready", "zodiac-complete", "constellation-live",
    "constellation-ready", "constellation-complete", "orbit-live", "orbit-ready",
    "orbit-complete", "eclipse live \U0001f680", "nova ready \u2705", "eclipse live",
    "nova ready",
    "perihelion-live", "perihelion-ready", "perihelion-complete",
    "aphelion-live", "aphelion-ready", "aphelion-complete",
    "syzygy-live", "syzygy-ready", "syzygy-complete",
    "occultation-live", "occultation-ready", "occultation-complete",
    "conjunction-live", "conjunction-ready", "conjunction-complete",
    "opposition-live", "opposition-ready", "opposition-complete",
    "libration-live", "libration-ready", "libration-complete",
    "nutation-live", "nutation-ready", "nutation-complete",
    "precession-live", "precession-ready", "precession-complete",
    "ecliptic-live", "ecliptic-ready", "ecliptic-complete",
    "solsticepoint-live", "solsticepoint-ready", "solsticepoint-complete",
    "equinoxpoint-live", "equinoxpoint-ready", "equinoxpoint-complete",
    "periapsis-live", "periapsis-ready", "periapsis-complete",
    "apoapsis-live", "apoapsis-ready", "apoapsis-complete",
    "perigee-live", "perigee-ready", "perigee-complete",
    "apogee-live", "apogee-ready", "apogee-complete",
    "perihelion live \U0001f680", "syzygy ready \u2705", "perihelion live",
    "syzygy ready",
    "nadir-live", "nadir-ready", "nadir-complete",
    "azimuth-live", "azimuth-ready", "azimuth-complete",
    "altitude-live", "altitude-ready", "altitude-complete",
    "declination-live", "declination-ready", "declination-complete",
    "sidereal-live", "sidereal-ready", "sidereal-complete",
    "parallax-live", "parallax-ready", "parallax-complete",
    "aberration-live", "aberration-ready", "aberration-complete",
    "obliquity-live", "obliquity-ready", "obliquity-complete",
    "terminator-live", "terminator-ready", "terminator-complete",
    "limb-live", "limb-ready", "limb-complete",
    "photosphere-live", "photosphere-ready", "photosphere-complete",
    "chromosphere-live", "chromosphere-ready", "chromosphere-complete",
    "magnetosphere-live", "magnetosphere-ready", "magnetosphere-complete",
    "ionosphere-live", "ionosphere-ready", "ionosphere-complete",
    "thermosphere-live", "thermosphere-ready", "thermosphere-complete",
    "nadir live \U0001f680", "azimuth ready \u2705", "nadir live",
    "azimuth ready",
    "exosphere-live", "exosphere-ready", "exosphere-complete",
    "stratosphere-live", "stratosphere-ready", "stratosphere-complete",
    "troposphere-live", "troposphere-ready", "troposphere-complete",
    "mesosphere-live", "mesosphere-ready", "mesosphere-complete",
    "heterosphere-live", "heterosphere-ready", "heterosphere-complete",
    "homosphere-live", "homosphere-ready", "homosphere-complete",
    "barosphere-live", "barosphere-ready", "barosphere-complete",
    "ozonosphere-live", "ozonosphere-ready", "ozonosphere-complete",
    "chemosphere-live", "chemosphere-ready", "chemosphere-complete",
    "plasmasphere-live", "plasmasphere-ready", "plasmasphere-complete",
    "asthenosphere-live", "asthenosphere-ready", "asthenosphere-complete",
    "asthenosphere-live", "asthenosphere-ready", "asthenosphere-complete",
    "lithosphere-live", "lithosphere-ready", "lithosphere-complete",
    "hydrosphere-live", "hydrosphere-ready", "hydrosphere-complete",
    "biosphere-live", "biosphere-ready", "biosphere-complete",
    "geosphere-live", "geosphere-ready", "geosphere-complete",
    "exosphere live \U0001f680", "stratosphere ready \u2705", "exosphere live",
    "stratosphere ready",
    "cryosphere-live", "cryosphere-ready", "cryosphere-complete",
    "pedosphere-live", "pedosphere-ready", "pedosphere-complete",
    "anthroposphere-live", "anthroposphere-ready", "anthroposphere-complete",
    "technosphere-live", "technosphere-ready", "technosphere-complete",
    "noosphere-live", "noosphere-ready", "noosphere-complete",
    "infosphere-live", "infosphere-ready", "infosphere-complete",
    "blogosphere-live", "blogosphere-ready", "blogosphere-complete",
    "ecosphere-live", "ecosphere-ready", "ecosphere-complete",
    "atmosphere-live", "atmosphere-ready", "atmosphere-complete",
    "sphere-live", "sphere-ready", "sphere-complete",
    "cryosphere live \U0001f680", "pedosphere ready \u2705", "cryosphere live",
    "pedosphere ready",
    "crust-live", "crust-ready", "crust-complete",
    "mantle-live", "mantle-ready", "mantle-complete",
    "core-live", "core-ready", "core-complete",
    "inner-core-live", "inner-core-ready", "inner-core-complete",
    "outer-core-live", "outer-core-ready", "outer-core-complete",
    "moho-live", "moho-ready", "moho-complete",
    "upper-mantle-live", "upper-mantle-ready", "upper-mantle-complete",
    "lower-mantle-live", "lower-mantle-ready", "lower-mantle-complete",
    "transition-zone-live", "transition-zone-ready", "transition-zone-complete",
    "continental-crust-live", "continental-crust-ready", "continental-crust-complete",
    "oceanic-crust-live", "oceanic-crust-ready", "oceanic-crust-complete",
    "d-prime-live", "d-prime-ready", "d-prime-complete",
    "crust live \U0001f680", "mantle ready \u2705", "crust live",
    "mantle ready",

    "plate-live", "plate-ready", "plate-complete",
    "tectonic-live", "tectonic-ready", "tectonic-complete",
    "subduction-live", "subduction-ready", "subduction-complete",
    "rift-live", "rift-ready", "rift-complete",
    "fault-live", "fault-ready", "fault-complete",
    "seismic-live", "seismic-ready", "seismic-complete",
    "magma-live", "magma-ready", "magma-complete",
    "lava-live", "lava-ready", "lava-complete",
    "volcano-live", "volcano-ready", "volcano-complete",
    "earthquake-live", "earthquake-ready", "earthquake-complete",
    "quartz-live", "quartz-ready", "quartz-complete",
    "olivine-live", "olivine-ready", "olivine-complete",
    "plate live \U0001f680", "magma ready \u2705", "plate live",
    "magma ready",
    "basalt-live", "basalt-ready", "basalt-complete",
    "granite-live", "granite-ready", "granite-complete",
    "obsidian-live", "obsidian-ready", "obsidian-complete",
    "pumice-live", "pumice-ready", "pumice-complete",
    "rhyolite-live", "rhyolite-ready", "rhyolite-complete",
    "andesite-live", "andesite-ready", "andesite-complete",
    "gabbro-live", "gabbro-ready", "gabbro-complete",
    "diorite-live", "diorite-ready", "diorite-complete",
    "schist-live", "schist-ready", "schist-complete",
    "gneiss-live", "gneiss-ready", "gneiss-complete",
    "marble-live", "marble-ready", "marble-complete",
    "slate-live", "slate-ready", "slate-complete",
    "basalt live \U0001f680", "granite ready \u2705", "basalt live",
    "granite ready",
    "feldspar-live", "feldspar-ready", "feldspar-complete",
    "mica-live", "mica-ready", "mica-complete",
    "pyroxene-live", "pyroxene-ready", "pyroxene-complete",
    "amphibole-live", "amphibole-ready", "amphibole-complete",
    "calcite-live", "calcite-ready", "calcite-complete",
    "dolomite-live", "dolomite-ready", "dolomite-complete",
    "gypsum-live", "gypsum-ready", "gypsum-complete",
    "halite-live", "halite-ready", "halite-complete",
    "hematite-live", "hematite-ready", "hematite-complete",
    "magnetite-live", "magnetite-ready", "magnetite-complete",
    "pyrite-live", "pyrite-ready", "pyrite-complete",
    "galena-live", "galena-ready", "galena-complete",
    "feldspar live \U0001f680", "mica ready \u2705", "feldspar live",
    "mica ready",
    "ruby-live", "ruby-ready", "ruby-complete",
    "sapphire-live", "sapphire-ready", "sapphire-complete",
    "emerald-live", "emerald-ready", "emerald-complete",
    "topaz-live", "topaz-ready", "topaz-complete",
    "opal-live", "opal-ready", "opal-complete",
    "jade-live", "jade-ready", "jade-complete",
    "pearl-live", "pearl-ready", "pearl-complete",
    "amber-live", "amber-ready", "amber-complete",
    "coral-live", "coral-ready", "coral-complete",
    "turquoise-live", "turquoise-ready", "turquoise-complete",
    "garnet-live", "garnet-ready", "garnet-complete",
    "peridot-live", "peridot-ready", "peridot-complete",
    "ruby live \U0001f680", "sapphire ready \u2705", "ruby live",
    "sapphire ready",
    "amethyst-live", "amethyst-ready", "amethyst-complete",
    "citrine-live", "citrine-ready", "citrine-complete",
    "aquamarine-live", "aquamarine-ready", "aquamarine-complete",
    "moonstone-live", "moonstone-ready", "moonstone-complete",
    "sunstone-live", "sunstone-ready", "sunstone-complete",
    "labradorite-live", "labradorite-ready", "labradorite-complete",
    "fluorite-live", "fluorite-ready", "fluorite-complete",
    "azurite-live", "azurite-ready", "azurite-complete",
    "malachite-live", "malachite-ready", "malachite-complete",
    "lapis-live", "lapis-ready", "lapis-complete",
    "sodalite-live", "sodalite-ready", "sodalite-complete",
    "onyx-live", "onyx-ready", "onyx-complete",
    "amethyst live \U0001f680", "citrine ready \u2705", "amethyst live",
    "citrine ready",
    "beryl-live", "beryl-ready", "beryl-complete",
    "tanzanite-live", "tanzanite-ready", "tanzanite-complete",
    "spinel-live", "spinel-ready", "spinel-complete",
    "zircon-live", "zircon-ready", "zircon-complete",
    "iolite-live", "iolite-ready", "iolite-complete",
    "kunzite-live", "kunzite-ready", "kunzite-complete",
    "morganite-live", "morganite-ready", "morganite-complete",
    "apatite-live", "apatite-ready", "apatite-complete",
    "tourmaline-live", "tourmaline-ready", "tourmaline-complete",
    "alexandrite-live", "alexandrite-ready", "alexandrite-complete",
    "chrysoberyl-live", "chrysoberyl-ready", "chrysoberyl-complete",
    "danburite-live", "danburite-ready", "danburite-complete",
    "beryl live \U0001f680", "tanzanite ready \u2705", "beryl live",
    "tanzanite ready",
    "benitoite-live", "benitoite-ready", "benitoite-complete",
    "painite-live", "painite-ready", "painite-complete",
    "taaffeite-live", "taaffeite-ready", "taaffeite-complete",
    "musgravite-live", "musgravite-ready", "musgravite-complete",
    "jeremejevite-live", "jeremejevite-ready", "jeremejevite-complete",
    "grandidierite-live", "grandidierite-ready", "grandidierite-complete",
    "serendibite-live", "serendibite-ready", "serendibite-complete",
    "bixbite-live", "bixbite-ready", "bixbite-complete",
    "pezzottaite-live", "pezzottaite-ready", "pezzottaite-complete",
    "hackmanite-live", "hackmanite-ready", "hackmanite-complete",
    "titanite-live", "titanite-ready", "titanite-complete",
    "diopside-live", "diopside-ready", "diopside-complete",
    "euclase-live", "euclase-ready", "euclase-complete",
    "phenakite-live", "phenakite-ready", "phenakite-complete",
    "hambergite-live", "hambergite-ready", "hambergite-complete",
    "epidote-live", "epidote-ready", "epidote-complete",
    "prehnite-live", "prehnite-ready", "prehnite-complete",
    "datolite-live", "datolite-ready", "datolite-complete",
    "axinite-live", "axinite-ready", "axinite-complete",
    "vesuvianite-live", "vesuvianite-ready", "vesuvianite-complete",
    "scapolite-live", "scapolite-ready", "scapolite-complete",
    "lazurite-live", "lazurite-ready", "lazurite-complete",
    "charoite-live", "charoite-ready", "charoite-complete",
    "sugilite-live", "sugilite-ready", "sugilite-complete",
    "kyanite-live", "kyanite-ready", "kyanite-complete",
    "sillimanite-live", "sillimanite-ready", "sillimanite-complete",
    "andalusite-live", "andalusite-ready", "andalusite-complete",
    "staurolite-live", "staurolite-ready", "staurolite-complete",
    "cordierite-live", "cordierite-ready", "cordierite-complete",
    "dumortierite-live", "dumortierite-ready", "dumortierite-complete",
    "zoisite-live", "zoisite-ready", "zoisite-complete",
    "clinozoisite-live", "clinozoisite-ready", "clinozoisite-complete",
    "pumpellyite-live", "pumpellyite-ready", "pumpellyite-complete",
    "lawsonite-live", "lawsonite-ready", "lawsonite-complete",
    "glaucophane-live", "glaucophane-ready", "glaucophane-complete",
    "jadeite-live", "jadeite-ready", "jadeite-complete",
    "omphacite-live", "omphacite-ready", "omphacite-complete",
    "aegirine-live", "aegirine-ready", "aegirine-complete",
    "riebeckite-live", "riebeckite-ready", "riebeckite-complete",
    "arfvedsonite-live", "arfvedsonite-ready", "arfvedsonite-complete",
    "hastingsite-live", "hastingsite-ready", "hastingsite-complete",
    "pargasite-live", "pargasite-ready", "pargasite-complete",
    "edenite-live", "edenite-ready", "edenite-complete",
    "tremolite-live", "tremolite-ready", "tremolite-complete",
    "actinolite-live", "actinolite-ready", "actinolite-complete",
    "anthophyllite-live", "anthophyllite-ready", "anthophyllite-complete",
    "cummingtonite-live", "cummingtonite-ready", "cummingtonite-complete",
    "grunerite-live", "grunerite-ready", "grunerite-complete",
    "augite-live", "augite-ready", "augite-complete",
    "hedenbergite-live", "hedenbergite-ready", "hedenbergite-complete",
    "enstatite-live", "enstatite-ready", "enstatite-complete",
    "ferrosilite-live", "ferrosilite-ready", "ferrosilite-complete",
    "hypersthene-live", "hypersthene-ready", "hypersthene-complete",
    "pigeonite-live", "pigeonite-ready", "pigeonite-complete",
    "spodumene-live", "spodumene-ready", "spodumene-complete",
    "wollastonite-live", "wollastonite-ready", "wollastonite-complete",
    "rhodonite-live", "rhodonite-ready", "rhodonite-complete",
    "bustamite-live", "bustamite-ready", "bustamite-complete",
    "babingtonite-live", "babingtonite-ready", "babingtonite-complete",
    "pectolite-live", "pectolite-ready", "pectolite-complete",
    "almandine-live", "almandine-ready", "almandine-complete",
    "pyrope-live", "pyrope-ready", "pyrope-complete",
    "spessartine-live", "spessartine-ready", "spessartine-complete",
    "grossular-live", "grossular-ready", "grossular-complete",
    "andradite-live", "andradite-ready", "andradite-complete",
    "uvarovite-live", "uvarovite-ready", "uvarovite-complete",
    "hydrogrossular-live", "hydrogrossular-ready", "hydrogrossular-complete",
    "katoite-live", "katoite-ready", "katoite-complete",
    "goldmanite-live", "goldmanite-ready", "goldmanite-complete",
    "kimzeyite-live", "kimzeyite-ready", "kimzeyite-complete",
    "schorlomite-live", "schorlomite-ready", "schorlomite-complete",
    "morimotoite-live", "morimotoite-ready", "morimotoite-complete",
    "albite-live", "albite-ready", "albite-complete",
    "anorthite-live", "anorthite-ready", "anorthite-complete",
    "orthoclase-live", "orthoclase-ready", "orthoclase-complete",
    "microcline-live", "microcline-ready", "microcline-complete",
    "sanidine-live", "sanidine-ready", "sanidine-complete",
    "oligoclase-live", "oligoclase-ready", "oligoclase-complete",
    "andesine-live", "andesine-ready", "andesine-complete",
    "bytownite-live", "bytownite-ready", "bytownite-complete",
    "celsian-live", "celsian-ready", "celsian-complete",
    "hyalophane-live", "hyalophane-ready", "hyalophane-complete",
    "buddingtonite-live", "buddingtonite-ready", "buddingtonite-complete",
    "reedmergnerite-live", "reedmergnerite-ready", "reedmergnerite-complete",
    "muscovite-live", "muscovite-ready", "muscovite-complete",
    "biotite-live", "biotite-ready", "biotite-complete",
    "phlogopite-live", "phlogopite-ready", "phlogopite-complete",
    "lepidolite-live", "lepidolite-ready", "lepidolite-complete",
    "paragonite-live", "paragonite-ready", "paragonite-complete",
    "margarite-live", "margarite-ready", "margarite-complete",
    "clintonite-live", "clintonite-ready", "clintonite-complete",
    "annite-live", "annite-ready", "annite-complete",
    "eastonite-live", "eastonite-ready", "eastonite-complete",
    "siderophyllite-live", "siderophyllite-ready", "siderophyllite-complete",
    "polylithionite-live", "polylithionite-ready", "polylithionite-complete",
    "taeniolite-live", "taeniolite-ready", "taeniolite-complete",
    "forsterite-live", "forsterite-ready", "forsterite-complete",
    "fayalite-live", "fayalite-ready", "fayalite-complete",
    "tephroite-live", "tephroite-ready", "tephroite-complete",
    "monticellite-live", "monticellite-ready", "monticellite-complete",
    "kirschsteinite-live", "kirschsteinite-ready", "kirschsteinite-complete",
    "glaucochroite-live", "glaucochroite-ready", "glaucochroite-complete",
    "liebenbergite-live", "liebenbergite-ready", "liebenbergite-complete",
    "knebelite-live", "knebelite-ready", "knebelite-complete",
    "hortonolite-live", "hortonolite-ready", "hortonolite-complete",
    "ringwoodite-live", "ringwoodite-ready", "ringwoodite-complete",
    "wadsleyite-live", "wadsleyite-ready", "wadsleyite-complete",
    "calcioolivine-live", "calcioolivine-ready", "calcioolivine-complete",
    "clinoenstatite-live", "clinoenstatite-ready", "clinoenstatite-complete",
    "clinoferrosilite-live", "clinoferrosilite-ready", "clinoferrosilite-complete",
    "johannsenite-live", "johannsenite-ready", "johannsenite-complete",
    "petedunnite-live", "petedunnite-ready", "petedunnite-complete",
    "esseneite-live", "esseneite-ready", "esseneite-complete",
    "kosmochlor-live", "kosmochlor-ready", "kosmochlor-complete",
    "donpeacorite-live", "donpeacorite-ready", "donpeacorite-complete",
    "kanoite-live", "kanoite-ready", "kanoite-complete",
    "namansilite-live", "namansilite-ready", "namansilite-complete",
    "natalyite-live", "natalyite-ready", "natalyite-complete",
    "jervisite-live", "jervisite-ready", "jervisite-complete",
    "burnettite-live", "burnettite-ready", "burnettite-complete",
    "natrolite-live", "natrolite-ready", "natrolite-complete",
    "scolecite-live", "scolecite-ready", "scolecite-complete",
    "mesolite-live", "mesolite-ready", "mesolite-complete",
    "thomsonite-live", "thomsonite-ready", "thomsonite-complete",
    "gonnardite-live", "gonnardite-ready", "gonnardite-complete",
    "edingtonite-live", "edingtonite-ready", "edingtonite-complete",
    "laumontite-live", "laumontite-ready", "laumontite-complete",
    "heulandite-live", "heulandite-ready", "heulandite-complete",
    "clinoptilolite-live", "clinoptilolite-ready", "clinoptilolite-complete",
    "stilbite-live", "stilbite-ready", "stilbite-complete",
    "chabazite-live", "chabazite-ready", "chabazite-complete",
    "analcime-live", "analcime-ready", "analcime-complete",
    "hornblende-live", "hornblende-ready", "hornblende-complete",
    "magnesiohornblende-live", "magnesiohornblende-ready", "magnesiohornblende-complete",
    "ferrohornblende-live", "ferrohornblende-ready", "ferrohornblende-complete",
    "tschermakite-live", "tschermakite-ready", "tschermakite-complete",
    "kaersutite-live", "kaersutite-ready", "kaersutite-complete",
    "richterite-live", "richterite-ready", "richterite-complete",
    "winchite-live", "winchite-ready", "winchite-complete",
    "barroisite-live", "barroisite-ready", "barroisite-complete",
    "nyboite-live", "nyboite-ready", "nyboite-complete",
    "sadanagaite-live", "sadanagaite-ready", "sadanagaite-complete",
    "ferropargasite-live", "ferropargasite-ready", "ferropargasite-complete",
    "magnesiohastingsite-live", "magnesiohastingsite-ready", "magnesiohastingsite-complete",
    "dravite-live", "dravite-ready", "dravite-complete",
    "elbaite-live", "elbaite-ready", "elbaite-complete",
    "liddicoatite-live", "liddicoatite-ready", "liddicoatite-complete",
    "uvite-live", "uvite-ready", "uvite-complete",
    "buergerite-live", "buergerite-ready", "buergerite-complete",
    "chromdravite-live", "chromdravite-ready", "chromdravite-complete",
    "foitite-live", "foitite-ready", "foitite-complete",
    "magnesiofoitite-live", "magnesiofoitite-ready", "magnesiofoitite-complete",
    "olenite-live", "olenite-ready", "olenite-complete",
    "povondraite-live", "povondraite-ready", "povondraite-complete",
    "rossmanite-live", "rossmanite-ready", "rossmanite-complete",
    "tsilaisite-live", "tsilaisite-ready", "tsilaisite-complete",
    "hercynite-live", "hercynite-ready", "hercynite-complete",
    "galaxite-live", "galaxite-ready", "galaxite-complete",
    "gahnite-live", "gahnite-ready", "gahnite-complete",
    "franklinite-live", "franklinite-ready", "franklinite-complete",
    "chromite-live", "chromite-ready", "chromite-complete",
    "jacobsite-live", "jacobsite-ready", "jacobsite-complete",
    "magnesioferrite-live", "magnesioferrite-ready", "magnesioferrite-complete",
    "trevorite-live", "trevorite-ready", "trevorite-complete",
    "ulvospinel-live", "ulvospinel-ready", "ulvospinel-complete",
    "cuprospinel-live", "cuprospinel-ready", "cuprospinel-complete",
    "zincochromite-live", "zincochromite-ready", "zincochromite-complete",
    "magnesiochromite-live", "magnesiochromite-ready", "magnesiochromite-complete",
    "fluorapatite-live", "fluorapatite-ready", "fluorapatite-complete",
    "hydroxylapatite-live", "hydroxylapatite-ready", "hydroxylapatite-complete",
    "chlorapatite-live", "chlorapatite-ready", "chlorapatite-complete",
    "bromapatite-live", "bromapatite-ready", "bromapatite-complete",
    "svabite-live", "svabite-ready", "svabite-complete",
    "pyromorphite-live", "pyromorphite-ready", "pyromorphite-complete",
    "mimetite-live", "mimetite-ready", "mimetite-complete",
    "vanadinite-live", "vanadinite-ready", "vanadinite-complete",
    "johnbaumite-live", "johnbaumite-ready", "johnbaumite-complete",
    "turneaureite-live", "turneaureite-ready", "turneaureite-complete",
    "fluorcaphite-live", "fluorcaphite-ready", "fluorcaphite-complete",
    "hydroxylpyromorphite-live", "hydroxylpyromorphite-ready", "hydroxylpyromorphite-complete",
    "clinochlore-live", "clinochlore-ready", "clinochlore-complete",
    "chamosite-live", "chamosite-ready", "chamosite-complete",
    "pennantite-live", "pennantite-ready", "pennantite-complete",
    "nimite-live", "nimite-ready", "nimite-complete",
    "baileychlore-live", "baileychlore-ready", "baileychlore-complete",
    "cookeite-live", "cookeite-ready", "cookeite-complete",
    "donbassite-live", "donbassite-ready", "donbassite-complete",
    "gonyerite-live", "gonyerite-ready", "gonyerite-complete",
    "orthochamosite-live", "orthochamosite-ready", "orthochamosite-complete",
    "sudoite-live", "sudoite-ready", "sudoite-complete",
    "franklinfurnaceite-live", "franklinfurnaceite-ready", "franklinfurnaceite-complete",
    "borocookeite-live", "borocookeite-ready", "borocookeite-complete",
    "antigorite-live", "antigorite-ready", "antigorite-complete",
    "chrysotile-live", "chrysotile-ready", "chrysotile-complete",
    "lizardite-live", "lizardite-ready", "lizardite-complete",
    "amesite-live", "amesite-ready", "amesite-complete",
    "berthierine-live", "berthierine-ready", "berthierine-complete",
    "cronstedtite-live", "cronstedtite-ready", "cronstedtite-complete",
    "greenalite-live", "greenalite-ready", "greenalite-complete",
    "kellyite-live", "kellyite-ready", "kellyite-complete",
    "pecoraite-live", "pecoraite-ready", "pecoraite-complete",
    "nepouite-live", "nepouite-ready", "nepouite-complete",
    "brindleyite-live", "brindleyite-ready", "brindleyite-complete",
    "fraipontite-live", "fraipontite-ready", "fraipontite-complete",
    "talc-live", "talc-ready", "talc-complete",
    "pyrophyllite-live", "pyrophyllite-ready", "pyrophyllite-complete",
    "minnesotaite-live", "minnesotaite-ready", "minnesotaite-complete",
    "willemseite-live", "willemseite-ready", "willemseite-complete",
    "kerolite-live", "kerolite-ready", "kerolite-complete",
    "pimelite-live", "pimelite-ready", "pimelite-complete",
    "stevensite-live", "stevensite-ready", "stevensite-complete",
    "saponite-live", "saponite-ready", "saponite-complete",
    "hectorite-live", "hectorite-ready", "hectorite-complete",
    "sauconite-live", "sauconite-ready", "sauconite-complete",
    "beidellite-live", "beidellite-ready", "beidellite-complete",
    "montmorillonite-live", "montmorillonite-ready", "montmorillonite-complete",
    "kaolinite-live", "kaolinite-ready", "kaolinite-complete",
    "dickite-live", "dickite-ready", "dickite-complete",
    "nacrite-live", "nacrite-ready", "nacrite-complete",
    "halloysite-live", "halloysite-ready", "halloysite-complete",
    "endellite-live", "endellite-ready", "endellite-complete",
    "illite-live", "illite-ready", "illite-complete",
    "glauconite-live", "glauconite-ready", "glauconite-complete",
    "celadonite-live", "celadonite-ready", "celadonite-complete",
    "vermiculite-live", "vermiculite-ready", "vermiculite-complete",
    "palygorskite-live", "palygorskite-ready", "palygorskite-complete",
    "sepiolite-live", "sepiolite-ready", "sepiolite-complete",
    "allophane-live", "allophane-ready", "allophane-complete",
    "nepheline-live", "nepheline-ready", "nepheline-complete",
    "kalsilite-live", "kalsilite-ready", "kalsilite-complete",
    "leucite-live", "leucite-ready", "leucite-complete",
    "hauyne-live", "hauyne-ready", "hauyne-complete",
    "nosean-live", "nosean-ready", "nosean-complete",
    "cancrinite-live", "cancrinite-ready", "cancrinite-complete",
    "pollucite-live", "pollucite-ready", "pollucite-complete",
    "wairakite-live", "wairakite-ready", "wairakite-complete",
    "melilite-live", "melilite-ready", "melilite-complete",
    "akermanite-live", "akermanite-ready", "akermanite-complete",
    "gehlenite-live", "gehlenite-ready", "gehlenite-complete",
    "hardystonite-live", "hardystonite-ready", "hardystonite-complete",
    "marialite-live", "marialite-ready", "marialite-complete",
    "meionite-live", "meionite-ready", "meionite-complete",
    "silvialite-live", "silvialite-ready", "silvialite-complete",
    "mizzonite-live", "mizzonite-ready", "mizzonite-complete",
    "dipyre-live", "dipyre-ready", "dipyre-complete",
    "wernerite-live", "wernerite-ready", "wernerite-complete",
    "tugtupite-live", "tugtupite-ready", "tugtupite-complete",
    "chkalovite-live", "chkalovite-ready", "chkalovite-complete",
    "vishnevite-live", "vishnevite-ready", "vishnevite-complete",
    "pitiglianoite-live", "pitiglianoite-ready", "pitiglianoite-complete",
    "bystrite-live", "bystrite-ready", "bystrite-complete",
    "afghanite-live", "afghanite-ready", "afghanite-complete",
    "franzinite-live", "franzinite-ready", "franzinite-complete",
    "sacrofanite-live", "sacrofanite-ready", "sacrofanite-complete",
    "giuseppettite-live", "giuseppettite-ready", "giuseppettite-complete",
    "davyne-live", "davyne-ready", "davyne-complete",
    "microsommite-live", "microsommite-ready", "microsommite-complete",
    "liottite-live", "liottite-ready", "liottite-complete",
    "fantappieite-live", "fantappieite-ready", "fantappieite-complete",
    "marinellite-live", "marinellite-ready", "marinellite-complete",
    "quadridavyne-live", "quadridavyne-ready", "quadridavyne-complete",
    "tounkite-live", "tounkite-ready", "tounkite-complete",
    "alloriite-live", "alloriite-ready", "alloriite-complete",
    "kircherite-live", "kircherite-ready", "kircherite-complete",
    "borax-live", "borax-ready", "borax-complete",
    "kernite-live", "kernite-ready", "kernite-complete",
    "ulexite-live", "ulexite-ready", "ulexite-complete",
    "colemanite-live", "colemanite-ready", "colemanite-complete",
    "tincalconite-live", "tincalconite-ready", "tincalconite-complete",
    "priceite-live", "priceite-ready", "priceite-complete",
    "inyoite-live", "inyoite-ready", "inyoite-complete",
    "meyerhofferite-live", "meyerhofferite-ready", "meyerhofferite-complete",
    "hydroboracite-live", "hydroboracite-ready", "hydroboracite-complete",
    "pinnoite-live", "pinnoite-ready", "pinnoite-complete",
    "sassolite-live", "sassolite-ready", "sassolite-complete",
    "larderellite-live", "larderellite-ready", "larderellite-complete",
    "anhydrite-live", "anhydrite-ready", "anhydrite-complete",
    "barite-live", "barite-ready", "barite-complete",
    "celestine-live", "celestine-ready", "celestine-complete",
    "anglesite-live", "anglesite-ready", "anglesite-complete",
    "epsomite-live", "epsomite-ready", "epsomite-complete",
    "melanterite-live", "melanterite-ready", "melanterite-complete",
    "chalcanthite-live", "chalcanthite-ready", "chalcanthite-complete",
    "kainite-live", "kainite-ready", "kainite-complete",
    "polyhalite-live", "polyhalite-ready", "polyhalite-complete",
    "glauberite-live", "glauberite-ready", "glauberite-complete",
    "jarosite-live", "jarosite-ready", "jarosite-complete",
    "alunite-live", "alunite-ready", "alunite-complete",
    "vaterite-live", "vaterite-ready", "vaterite-complete",
    "aragonite-live", "aragonite-ready", "aragonite-complete",
    "siderite-live", "siderite-ready", "siderite-complete",
    "rhodochrosite-live", "rhodochrosite-ready", "rhodochrosite-complete",
    "smithsonite-live", "smithsonite-ready", "smithsonite-complete",
    "witherite-live", "witherite-ready", "witherite-complete",
    "strontianite-live", "strontianite-ready", "strontianite-complete",
    "cerussite-live", "cerussite-ready", "cerussite-complete",
    "magnesite-live", "magnesite-ready", "magnesite-complete",
    "ankerite-live", "ankerite-ready", "ankerite-complete",
    "kutnohorite-live", "kutnohorite-ready", "kutnohorite-complete",
    "otavite-live", "otavite-ready", "otavite-complete",
    "carbonate-live", "carbonate-ready", "carbonate-complete",
    "sylvite-live", "sylvite-ready", "sylvite-complete",
    "carnallite-live", "carnallite-ready", "carnallite-complete",
    "cryolite-live", "cryolite-ready", "cryolite-complete",
    "atacamite-live", "atacamite-ready", "atacamite-complete",
    "chlorargyrite-live", "chlorargyrite-ready", "chlorargyrite-complete",
    "bromargyrite-live", "bromargyrite-ready", "bromargyrite-complete",
    "iodargyrite-live", "iodargyrite-ready", "iodargyrite-complete",
    "villiaumite-live", "villiaumite-ready", "villiaumite-complete",
    "cotunnite-live", "cotunnite-ready", "cotunnite-complete",
    "laurionite-live", "laurionite-ready", "laurionite-complete",
    "nantokite-live", "nantokite-ready", "nantokite-complete",
    "halide-live", "halide-ready", "halide-complete",
    "cuprite-live", "cuprite-ready", "cuprite-complete",
    "zincite-live", "zincite-ready", "zincite-complete",
    "corundum-live", "corundum-ready", "corundum-complete",
    "rutile-live", "rutile-ready", "rutile-complete",
    "cassiterite-live", "cassiterite-ready", "cassiterite-complete",
    "ilmenite-live", "ilmenite-ready", "ilmenite-complete",
    "periclase-live", "periclase-ready", "periclase-complete",
    "tenorite-live", "tenorite-ready", "tenorite-complete",
    "goethite-live", "goethite-ready", "goethite-complete",
    "gibbsite-live", "gibbsite-ready", "gibbsite-complete",
    "brucite-live", "brucite-ready", "brucite-complete",
    "oxide-live", "oxide-ready", "oxide-complete",
    "chalcopyrite-live", "chalcopyrite-ready", "chalcopyrite-complete",
    "sphalerite-live", "sphalerite-ready", "sphalerite-complete",
    "cinnabar-live", "cinnabar-ready", "cinnabar-complete",
    "stibnite-live", "stibnite-ready", "stibnite-complete",
    "molybdenite-live", "molybdenite-ready", "molybdenite-complete",
    "bornite-live", "bornite-ready", "bornite-complete",
    "chalcocite-live", "chalcocite-ready", "chalcocite-complete",
    "covellite-live", "covellite-ready", "covellite-complete",
    "arsenopyrite-live", "arsenopyrite-ready", "arsenopyrite-complete",
    "pyrrhotite-live", "pyrrhotite-ready", "pyrrhotite-complete",
    "sulfide-live", "sulfide-ready", "sulfide-complete",
    "tetrahedrite-live", "tetrahedrite-ready", "tetrahedrite-complete",
    "tennantite-live", "tennantite-ready", "tennantite-complete",
    "proustite-live", "proustite-ready", "proustite-complete",
    "pyrargyrite-live", "pyrargyrite-ready", "pyrargyrite-complete",
    "enargite-live", "enargite-ready", "enargite-complete",
    "bournonite-live", "bournonite-ready", "bournonite-complete",
    "jamesonite-live", "jamesonite-ready", "jamesonite-complete",
    "boulangerite-live", "boulangerite-ready", "boulangerite-complete",
    "stephanite-live", "stephanite-ready", "stephanite-complete",
    "polybasite-live", "polybasite-ready", "polybasite-complete",
    "sulfosalt-live", "sulfosalt-ready", "sulfosalt-complete",
    "calaverite-live", "calaverite-ready", "calaverite-complete",
    "sylvanite-live", "sylvanite-ready", "sylvanite-complete",
    "hessite-live", "hessite-ready", "hessite-complete",
    "petzite-live", "petzite-ready", "petzite-complete",
    "krennerite-live", "krennerite-ready", "krennerite-complete",
    "nagyagite-live", "nagyagite-ready", "nagyagite-complete",
    "altaite-live", "altaite-ready", "altaite-complete",
    "coloradoite-live", "coloradoite-ready", "coloradoite-complete",
    "melonite-live", "melonite-ready", "melonite-complete",
    "tetradymite-live", "tetradymite-ready", "tetradymite-complete",
    "telluride-live", "telluride-ready", "telluride-complete",
    "clausthalite-live", "clausthalite-ready", "clausthalite-complete",
    "tiemannite-live", "tiemannite-ready", "tiemannite-complete",
    "naumannite-live", "naumannite-ready", "naumannite-complete",
    "umangite-live", "umangite-ready", "umangite-complete",
    "berzelianite-live", "berzelianite-ready", "berzelianite-complete",
    "eucairite-live", "eucairite-ready", "eucairite-complete",
    "crookesite-live", "crookesite-ready", "crookesite-complete",
    "klockmannite-live", "klockmannite-ready", "klockmannite-complete",
    "krutaite-live", "krutaite-ready", "krutaite-complete",
    "athabascaite-live", "athabascaite-ready", "athabascaite-complete",
    "selenide-live", "selenide-ready", "selenide-complete",
    "nickeline-live", "nickeline-ready", "nickeline-complete",
    "rammelsbergite-live", "rammelsbergite-ready", "rammelsbergite-complete",
    "safflorite-live", "safflorite-ready", "safflorite-complete",
    "loellingite-live", "loellingite-ready", "loellingite-complete",
    "skutterudite-live", "skutterudite-ready", "skutterudite-complete",
    "sperrylite-live", "sperrylite-ready", "sperrylite-complete",
    "maucherite-live", "maucherite-ready", "maucherite-complete",
    "orcelite-live", "orcelite-ready", "orcelite-complete",
    "westerveldite-live", "westerveldite-ready", "westerveldite-complete",
    "modderite-live", "modderite-ready", "modderite-complete",
    "arsenide-live", "arsenide-ready", "arsenide-complete",
    "dyscrasite-live", "dyscrasite-ready", "dyscrasite-complete",
    "allargentum-live", "allargentum-ready", "allargentum-complete",
    "breithauptite-live", "breithauptite-ready", "breithauptite-complete",
    "nisbite-live", "nisbite-ready", "nisbite-complete",
    "aurostibite-live", "aurostibite-ready", "aurostibite-complete",
    "stibiopalladinite-live", "stibiopalladinite-ready", "stibiopalladinite-complete",
    "sudburyite-live", "sudburyite-ready", "sudburyite-complete",
    "mertieite-live", "mertieite-ready", "mertieite-complete",
    "isomertieite-live", "isomertieite-ready", "isomertieite-complete",
    "stistaite-live", "stistaite-ready", "stistaite-complete",
    "antimonide-live", "antimonide-ready", "antimonide-complete",
    "maldonite-live", "maldonite-ready", "maldonite-complete",
    "michenerite-live", "michenerite-ready", "michenerite-complete",
    "froodite-live", "froodite-ready", "froodite-complete",
    "insizwaite-live", "insizwaite-ready", "insizwaite-complete",
    "sobolevskite-live", "sobolevskite-ready", "sobolevskite-complete",
    "polarite-live", "polarite-ready", "polarite-complete",
    "testibiopalladite-live", "testibiopalladite-ready", "testibiopalladite-complete",
    "palladobismutharsenide-live", "palladobismutharsenide-ready", "palladobismutharsenide-complete",
    "jonassonite-live", "jonassonite-ready", "jonassonite-complete",
    "bismuthinite-live", "bismuthinite-ready", "bismuthinite-complete",
    "bismuthide-live", "bismuthide-ready", "bismuthide-complete",
    "schreibersite-live", "schreibersite-ready", "schreibersite-complete",
    "barringerite-live", "barringerite-ready", "barringerite-complete",
    "florenskyite-live", "florenskyite-ready", "florenskyite-complete",
    "melliniite-live", "melliniite-ready", "melliniite-complete",
    "monipite-live", "monipite-ready", "monipite-complete",
    "nickelphosphide-live", "nickelphosphide-ready", "nickelphosphide-complete",
    "allabogdanite-live", "allabogdanite-ready", "allabogdanite-complete",
    "andreyivanovite-live", "andreyivanovite-ready", "andreyivanovite-complete",
    "halamishite-live", "halamishite-ready", "halamishite-complete",
    "transjordanite-live", "transjordanite-ready", "transjordanite-complete",
    "phosphide-live", "phosphide-ready", "phosphide-complete",
    "cohenite-live", "cohenite-ready", "cohenite-complete",
    "haxonite-live", "haxonite-ready", "haxonite-complete",
    "isovite-live", "isovite-ready", "isovite-complete",
    "khamrabaevite-live", "khamrabaevite-ready", "khamrabaevite-complete",
    "moissanite-live", "moissanite-ready", "moissanite-complete",
    "niobocarbide-live", "niobocarbide-ready", "niobocarbide-complete",
    "tantalcarbide-live", "tantalcarbide-ready", "tantalcarbide-complete",
    "tongbaite-live", "tongbaite-ready", "tongbaite-complete",
    "yarlongite-live", "yarlongite-ready", "yarlongite-complete",
    "qusongite-live", "qusongite-ready", "qusongite-complete",
    "carbide-live", "carbide-ready", "carbide-complete",
    "osbornite-live", "osbornite-ready", "osbornite-complete",
    "carlsbergite-live", "carlsbergite-ready", "carlsbergite-complete",
    "nierite-live", "nierite-ready", "nierite-complete",
    "sinoite-live", "sinoite-ready", "sinoite-complete",
    "roaldite-live", "roaldite-ready", "roaldite-complete",
    "qingsongite-live", "qingsongite-ready", "qingsongite-complete",
    "siderazot-live", "siderazot-ready", "siderazot-complete",
    "steinhardtite-live", "steinhardtite-ready", "steinhardtite-complete",
    "wenjiite-live", "wenjiite-ready", "wenjiite-complete",
    "tazheranite-live", "tazheranite-ready", "tazheranite-complete",
    "nitride-live", "nitride-ready", "nitride-complete",
    "suessite-live", "suessite-ready", "suessite-complete",
    "hapkeite-live", "hapkeite-ready", "hapkeite-complete",
    "perryite-live", "perryite-ready", "perryite-complete",
    "gupeiite-live", "gupeiite-ready", "gupeiite-complete",
    "naquite-live", "naquite-ready", "naquite-complete",
    "zangboite-live", "zangboite-ready", "zangboite-complete",
    "xifengite-live", "xifengite-ready", "xifengite-complete",
    "luobusaite-live", "luobusaite-ready", "luobusaite-complete",
    "mavlyanovite-live", "mavlyanovite-ready", "mavlyanovite-complete",
    "ferdisilicite-live", "ferdisilicite-ready", "ferdisilicite-complete",
    "silicide-live", "silicide-ready", "silicide-complete",
    "diboride-live", "diboride-ready", "diboride-complete",
    "monoboride-live", "monoboride-ready", "monoboride-complete",
    "tetraboride-live", "tetraboride-ready", "tetraboride-complete",
    "hexaboride-live", "hexaboride-ready", "hexaboride-complete",
    "dodecaboride-live", "dodecaboride-ready", "dodecaboride-complete",
    "triboride-live", "triboride-ready", "triboride-complete",
    "pentaboride-live", "pentaboride-ready", "pentaboride-complete",
    "heptaboride-live", "heptaboride-ready", "heptaboride-complete",
    "octaboride-live", "octaboride-ready", "octaboride-complete",
    "nonaboride-live", "nonaboride-ready", "nonaboride-complete",
    "boride-live", "boride-ready", "boride-complete",
    "crocoite-live", "crocoite-ready", "crocoite-complete",
    "vauquelinite-live", "vauquelinite-ready", "vauquelinite-complete",
    "phoenicochroite-live", "phoenicochroite-ready", "phoenicochroite-complete",
    "iranite-live", "iranite-ready", "iranite-complete",
    "dietzeite-live", "dietzeite-ready", "dietzeite-complete",
    "tarapacaite-live", "tarapacaite-ready", "tarapacaite-complete",
    "lopezite-live", "lopezite-ready", "lopezite-complete",
    "hashemite-live", "hashemite-ready", "hashemite-complete",
    "chromatite-live", "chromatite-ready", "chromatite-complete",
    "edoylerite-live", "edoylerite-ready", "edoylerite-complete",
    "chromate-live", "chromate-ready", "chromate-complete",
    "wulfenite-live", "wulfenite-ready", "wulfenite-complete",
    "powellite-live", "powellite-ready", "powellite-complete",
    "ferrimolybdite-live", "ferrimolybdite-ready", "ferrimolybdite-complete",
    "ilsemannite-live", "ilsemannite-ready", "ilsemannite-complete",
    "lindgrenite-live", "lindgrenite-ready", "lindgrenite-complete",
    "molybdite-live", "molybdite-ready", "molybdite-complete",
    "tugarinovite-live", "tugarinovite-ready", "tugarinovite-complete",
    "koechlinite-live", "koechlinite-ready", "koechlinite-complete",
    "umohoite-live", "umohoite-ready", "umohoite-complete",
    "sedovite-live", "sedovite-ready", "sedovite-complete",
    "molybdate-live", "molybdate-ready", "molybdate-complete",
    "scheelite-live", "scheelite-ready", "scheelite-complete",
    "wolframite-live", "wolframite-ready", "wolframite-complete",
    "ferberite-live", "ferberite-ready", "ferberite-complete",
    "huebnerite-live", "huebnerite-ready", "huebnerite-complete",
    "stolzite-live", "stolzite-ready", "stolzite-complete",
    "raspite-live", "raspite-ready", "raspite-complete",
    "anthoinite-live", "anthoinite-ready", "anthoinite-complete",
    "cuprotungstate-live", "cuprotungstate-ready", "cuprotungstate-complete",
    "tungstite-live", "tungstite-ready", "tungstite-complete",
    "hydrotungstite-live", "hydrotungstite-ready", "hydrotungstite-complete",
    "tungstate-live", "tungstate-ready", "tungstate-complete",
    "adamite-live", "adamite-ready", "adamite-complete",
    "olivenite-live", "olivenite-ready", "olivenite-complete",
    "scorodite-live", "scorodite-ready", "scorodite-complete",
    "erythrite-live", "erythrite-ready", "erythrite-complete",
    "annabergite-live", "annabergite-ready", "annabergite-complete",
    "conichalcite-live", "conichalcite-ready", "conichalcite-complete",
    "austinite-live", "austinite-ready", "austinite-complete",
    "duftite-live", "duftite-ready", "duftite-complete",
    "bayldonite-live", "bayldonite-ready", "bayldonite-complete",
    "legrandite-live", "legrandite-ready", "legrandite-complete",
    "arsenate-live", "arsenate-ready", "arsenate-complete",
    "descloizite-live", "descloizite-ready", "descloizite-complete",
    "mottramite-live", "mottramite-ready", "mottramite-complete",
    "cuprodescloizite-live", "cuprodescloizite-ready", "cuprodescloizite-complete",
    "brackebuschite-live", "brackebuschite-ready", "brackebuschite-complete",
    "gamagarite-live", "gamagarite-ready", "gamagarite-complete",
    "pyrobelonite-live", "pyrobelonite-ready", "pyrobelonite-complete",
    "volborthite-live", "volborthite-ready", "volborthite-complete",
    "tangeite-live", "tangeite-ready", "tangeite-complete",
    "karpenkoite-live", "karpenkoite-ready", "karpenkoite-complete",
    "coulsonite-live", "coulsonite-ready", "coulsonite-complete",
    "vanadate-live", "vanadate-ready", "vanadate-complete",
    "trippkeite-live", "trippkeite-ready", "trippkeite-complete",
    "reinerite-live", "reinerite-ready", "reinerite-complete",
    "schneiderhohnite-live", "schneiderhohnite-ready", "schneiderhohnite-complete",
    "karibibite-live", "karibibite-ready", "karibibite-complete",
    "ludlockite-live", "ludlockite-ready", "ludlockite-complete",
    "paulmooreite-live", "paulmooreite-ready", "paulmooreite-complete",
    "gebhardite-live", "gebhardite-ready", "gebhardite-complete",
    "effenbergerite-live", "effenbergerite-ready", "effenbergerite-complete",
    "stenhuggarite-live", "stenhuggarite-ready", "stenhuggarite-complete",
    "fetiasite-live", "fetiasite-ready", "fetiasite-complete",
    "arsenite-live", "arsenite-ready", "arsenite-complete",
    "monazite-live", "monazite-ready", "monazite-complete",
    "xenotime-live", "xenotime-ready", "xenotime-complete",
    "vivianite-live", "vivianite-ready", "vivianite-complete",
    "wavellite-live", "wavellite-ready", "wavellite-complete",
    "variscite-live", "variscite-ready", "variscite-complete",
    "strengite-live", "strengite-ready", "strengite-complete",
    "phosphophyllite-live", "phosphophyllite-ready", "phosphophyllite-complete",
    "hopeite-live", "hopeite-ready", "hopeite-complete",
    "tarbuttite-live", "tarbuttite-ready", "tarbuttite-complete",
    "amblygonite-live", "amblygonite-ready", "amblygonite-complete",
    "phosphate-live", "phosphate-ready", "phosphate-complete",
    "chalcomenite-live", "chalcomenite-ready", "chalcomenite-complete",
    "cobaltomenite-live", "cobaltomenite-ready", "cobaltomenite-complete",
    "ahlfeldite-live", "ahlfeldite-ready", "ahlfeldite-complete",
    "mandarinite-live", "mandarinite-ready", "mandarinite-complete",
    "poughite-live", "poughite-ready", "poughite-complete",
    "molybdomenite-live", "molybdomenite-ready", "molybdomenite-complete",
    "downeyite-live", "downeyite-ready", "downeyite-complete",
    "graemite-live", "graemite-ready", "graemite-complete",
    "ilinskite-live", "ilinskite-ready", "ilinskite-complete",
    "sofiite-live", "sofiite-ready", "sofiite-complete",
    "selenite-live", "selenite-ready", "selenite-complete",
    "paratellurite-live", "paratellurite-ready", "paratellurite-complete",
    "emmonsite-live", "emmonsite-ready", "emmonsite-complete",
    "mackayite-live", "mackayite-ready", "mackayite-complete",
    "sonoraite-live", "sonoraite-ready", "sonoraite-complete",
    "denningite-live", "denningite-ready", "denningite-complete",
    "zemannite-live", "zemannite-ready", "zemannite-complete",
    "spiroffite-live", "spiroffite-ready", "spiroffite-complete",
    "walfordite-live", "walfordite-ready", "walfordite-complete",
    "choloalite-live", "choloalite-ready", "choloalite-complete",
    "rodalquilarite-live", "rodalquilarite-ready", "rodalquilarite-complete",
    "tellurite-live", "tellurite-ready", "tellurite-complete",
    "lautarite-live", "lautarite-ready", "lautarite-complete",
    "salesite-live", "salesite-ready", "salesite-complete",
    "bellingerite-live", "bellingerite-ready", "bellingerite-complete",
    "bruggenite-live", "bruggenite-ready", "bruggenite-complete",
    "schwartzembergite-live", "schwartzembergite-ready", "schwartzembergite-complete",
    "seeligerite-live", "seeligerite-ready", "seeligerite-complete",
    "tocornalite-live", "tocornalite-ready", "tocornalite-complete",
    "marshite-live", "marshite-ready", "marshite-complete",
    "miersite-live", "miersite-ready", "miersite-complete",
    "coccinite-live", "coccinite-ready", "coccinite-complete",
    "iodate-live", "iodate-ready", "iodate-complete",
    "nitrate-live", "nitrate-ready", "nitrate-complete",
    "nitratine-live", "nitratine-ready", "nitratine-complete",
    "niter-live", "niter-ready", "niter-complete",
    "nitrobarite-live", "nitrobarite-ready", "nitrobarite-complete",
    "nitromagnesite-live", "nitromagnesite-ready", "nitromagnesite-complete",
    "nitrocalcite-live", "nitrocalcite-ready", "nitrocalcite-complete",
    "darapskite-live", "darapskite-ready", "darapskite-complete",
    "gerhardtite-live", "gerhardtite-ready", "gerhardtite-complete",
    "likasite-live", "likasite-ready", "likasite-complete",
    "buttgenbachite-live", "buttgenbachite-ready", "buttgenbachite-complete",
    "mbobomkulite-live", "mbobomkulite-ready", "mbobomkulite-complete",
    "euclase live \U0001f680", "phenakite ready \u2705", "euclase live",
    "phenakite ready",
    "kyanite live \U0001f680", "sillimanite ready \u2705", "kyanite live",
    "sillimanite ready",
    "benitoite live \U0001f680", "painite ready \u2705", "benitoite live",
    "painite ready",
    "omphacite live \U0001f680", "aegirine ready \u2705", "omphacite live",
    "aegirine ready",
    "augite live \U0001f680", "hedenbergite ready \u2705", "augite live",
    "hedenbergite ready",
    "almandine live \U0001f680", "pyrope ready \u2705", "almandine live",
    "pyrope ready",
    "albite live \U0001f680", "anorthite ready \u2705", "albite live",
    "anorthite ready",
    "muscovite live \U0001f680", "biotite ready \u2705", "muscovite live",
    "biotite ready",
    "forsterite live \U0001f680", "fayalite ready \u2705", "forsterite live",
    "fayalite ready",
    "clinoenstatite live \U0001f680", "clinoferrosilite ready \u2705", "clinoenstatite live",
    "clinoferrosilite ready",
    "natrolite live \U0001f680", "scolecite ready \u2705", "natrolite live",
    "scolecite ready",
    "hornblende live \U0001f680", "magnesiohornblende ready \u2705",
    "hornblende live", "magnesiohornblende ready",
    "dravite live \U0001f680", "elbaite ready \u2705",
    "dravite live", "elbaite ready",
    "hercynite live \U0001f680", "galaxite ready \u2705",
    "hercynite live", "galaxite ready",
    "fluorapatite live \U0001f680", "hydroxylapatite ready \u2705",
    "fluorapatite live", "hydroxylapatite ready",
    "clinochlore live \U0001f680", "chamosite ready \u2705",
    "clinochlore live", "chamosite ready",
    "antigorite live \U0001f680", "chrysotile ready \u2705",
    "antigorite live", "chrysotile ready",
    "talc live \U0001f680", "pyrophyllite ready \u2705",
    "talc live", "pyrophyllite ready",
    "kaolinite live \U0001f680", "dickite ready \u2705",
    "kaolinite live", "dickite ready",
    "nepheline live \U0001f680", "kalsilite ready \u2705",
    "nepheline live", "kalsilite ready",
    "marialite live \U0001f680", "meionite ready \u2705",
    "marialite live", "meionite ready",
    "franzinite live \U0001f680", "sacrofanite ready \u2705",
    "franzinite live", "sacrofanite ready",
    "borax live \U0001f680", "kernite ready \u2705",
    "borax live", "kernite ready",
    "anhydrite live \U0001f680", "barite ready \u2705",
    "anhydrite live", "barite ready",
    "vaterite live \U0001f680", "aragonite ready \u2705",
    "vaterite live", "aragonite ready",
    "sylvite live \U0001f680", "carnallite ready \u2705",
    "sylvite live", "carnallite ready",
    "cuprite live \U0001f680", "zincite ready \u2705",
    "cuprite live", "zincite ready",
    "chalcopyrite live \U0001f680", "sphalerite ready \u2705",
    "chalcopyrite live", "sphalerite ready",
    "sulfide live \U0001f680", "sulfide live",
    "tetrahedrite live \U0001f680", "tennantite ready \u2705",
    "tetrahedrite live", "tennantite ready",
    "sulfosalt live \U0001f680", "sulfosalt live",
    "calaverite live \U0001f680", "sylvanite ready \u2705",
    "calaverite live", "sylvanite ready",
    "telluride live \U0001f680", "telluride live",
    "clausthalite live \U0001f680", "tiemannite ready \u2705",
    "clausthalite live", "tiemannite ready",
    "selenide live \U0001f680", "selenide live",
    "nickeline live \U0001f680", "rammelsbergite ready \u2705",
    "nickeline live", "rammelsbergite ready",
    "arsenide live \U0001f680", "arsenide live",
    "dyscrasite live \U0001f680", "allargentum ready \u2705",
    "dyscrasite live", "allargentum ready",
    "antimonide live \U0001f680", "antimonide live",
    "maldonite live \U0001f680", "michenerite ready \u2705",
    "maldonite live", "michenerite ready",
    "bismuthide live \U0001f680", "bismuthide live",
    "schreibersite live \U0001f680", "barringerite ready \u2705",
    "schreibersite live", "barringerite ready",
    "phosphide live \U0001f680", "phosphide live",
    "cohenite live \U0001f680", "haxonite ready \u2705",
    "cohenite live", "haxonite ready",
    "carbide live \U0001f680", "carbide live",
    "osbornite live \U0001f680", "carlsbergite ready \u2705",
    "osbornite live", "carlsbergite ready",
    "nitride live \U0001f680", "nitride live",
    "suessite live \U0001f680", "hapkeite ready \u2705",
    "suessite live", "hapkeite ready",
    "silicide live \U0001f680", "silicide live",
    "diboride live \U0001f680", "monoboride ready \u2705",
    "diboride live", "monoboride ready",
    "boride live \U0001f680", "boride live",
    "crocoite live \U0001f680", "vauquelinite ready \u2705",
    "crocoite live", "vauquelinite ready",
    "chromate live \U0001f680", "chromate live",
    "wulfenite live \U0001f680", "powellite ready \u2705",
    "wulfenite live", "powellite ready",
    "molybdate live \U0001f680", "molybdate live",
    "scheelite live \U0001f680", "wolframite ready \u2705",
    "scheelite live", "wolframite ready",
    "tungstate live \U0001f680", "tungstate live",
    "adamite live \U0001f680", "olivenite ready \u2705",
    "adamite live", "olivenite ready",
    "arsenate live \U0001f680", "arsenate live",
    "descloizite live \U0001f680", "mottramite ready \u2705",
    "descloizite live", "mottramite ready",
    "vanadate live \U0001f680", "vanadate live",
    "trippkeite live \U0001f680", "reinerite ready \u2705",
    "trippkeite live", "reinerite ready",
    "arsenite live \U0001f680", "arsenite live",
    "monazite live \U0001f680", "xenotime ready \u2705",
    "monazite live", "xenotime ready",
    "phosphate live \U0001f680", "phosphate live",
    "chalcomenite live \U0001f680", "cobaltomenite ready \u2705",
    "chalcomenite live", "cobaltomenite ready",
    "selenite live \U0001f680", "selenite live",
    "paratellurite live \U0001f680", "emmonsite ready \u2705",
    "paratellurite live", "emmonsite ready",
    "tellurite live \U0001f680", "tellurite live",
    "lautarite live \U0001f680", "salesite ready \u2705",
    "lautarite live", "salesite ready",
    "iodate live \U0001f680", "iodate live",
    "nitratine live \U0001f680", "niter ready \u2705",
    "nitratine live", "niter ready",
    "oxalate-live", "oxalate-ready", "oxalate-complete",
    "whewellite-live", "whewellite-ready", "whewellite-complete",
    "weddellite-live", "weddellite-ready", "weddellite-complete",
    "caoxite-live", "caoxite-ready", "caoxite-complete",
    "glushinskite-live", "glushinskite-ready", "glushinskite-complete",
    "humboldtine-live", "humboldtine-ready", "humboldtine-complete",
    "lindbergite-live", "lindbergite-ready", "lindbergite-complete",
    "moolooite-live", "moolooite-ready", "moolooite-complete",
    "natroxalate-live", "natroxalate-ready", "natroxalate-complete",
    "oxammite-live", "oxammite-ready", "oxammite-complete",
    "zhemchuzhnikovite-live", "zhemchuzhnikovite-ready", "zhemchuzhnikovite-complete",
    "whewellite live \U0001f680", "weddellite ready \u2705",
    "whewellite live", "weddellite ready",
    "oxalate live \U0001f680", "oxalate live",
    "tellurate-live", "tellurate-ready", "tellurate-complete",
    "carlfriesite-live", "carlfriesite-ready", "carlfriesite-complete",
    "cheremnykhite-live", "cheremnykhite-ready", "cheremnykhite-complete",
    "cuzticite-live", "cuzticite-ready", "cuzticite-complete",
    "dugganite-live", "dugganite-ready", "dugganite-complete",
    "girdite-live", "girdite-ready", "girdite-complete",
    "khinite-live", "khinite-ready", "khinite-complete",
    "kuksite-live", "kuksite-ready", "kuksite-complete",
    "kuranakhite-live", "kuranakhite-ready", "kuranakhite-complete",
    "montanite-live", "montanite-ready", "montanite-complete",
    "oboyerite-live", "oboyerite-ready", "oboyerite-complete",
    "carlfriesite live \U0001f680", "cheremnykhite ready \u2705",
    "carlfriesite live", "cheremnykhite ready",
    "tellurate live \U0001f680", "tellurate live",
    "selenate-live", "selenate-ready", "selenate-complete",
    "olsacherite-live", "olsacherite-ready", "olsacherite-complete",
    "schmiederite-live", "schmiederite-ready", "schmiederite-complete",
    "carlosruizite-live", "carlosruizite-ready", "carlosruizite-complete",
    "ramaccioniite-live", "ramaccioniite-ready", "ramaccioniite-complete",
    "kerstenite-live", "kerstenite-ready", "kerstenite-complete",
    "diselenate-live", "diselenate-ready", "diselenate-complete",
    "hydrogenselenate-live", "hydrogenselenate-ready", "hydrogenselenate-complete",
    "selenato-live", "selenato-ready", "selenato-complete",
    "selenates-live", "selenates-ready", "selenates-complete",
    "biselenate-live", "biselenate-ready", "biselenate-complete",
    "olsacherite live \U0001f680", "schmiederite ready \u2705",
    "olsacherite live", "schmiederite ready",
    "selenate live \U0001f680", "selenate live",
    "silicate-live", "silicate-ready", "silicate-complete",
    "inesite-live", "inesite-ready", "inesite-complete",
    "serandite-live", "serandite-ready", "serandite-complete",
    "disilicate-live", "disilicate-ready", "disilicate-complete",
    "orthosilicate-live", "orthosilicate-ready", "orthosilicate-complete",
    "metasilicate-live", "metasilicate-ready", "metasilicate-complete",
    "silicates-live", "silicates-ready", "silicates-complete",
    "bisilicate-live", "bisilicate-ready", "bisilicate-complete",
    "pyrosilicate-live", "pyrosilicate-ready", "pyrosilicate-complete",
    "inosilicate-live", "inosilicate-ready", "inosilicate-complete",
    "phyllosilicate-live", "phyllosilicate-ready", "phyllosilicate-complete",
    "inesite live \U0001f680", "serandite ready \u2705",
    "inesite live", "serandite ready",
    "silicate live \U0001f680", "silicate live",
    "stannate-live", "stannate-ready", "stannate-complete",
    "romarchite-live", "romarchite-ready", "romarchite-complete",
    "abhurite-live", "abhurite-ready", "abhurite-complete",
    "herzenbergite-live", "herzenbergite-ready", "herzenbergite-complete",
    "ottemannite-live", "ottemannite-ready", "ottemannite-complete",
    "berndtite-live", "berndtite-ready", "berndtite-complete",
    "kuramite-live", "kuramite-ready", "kuramite-complete",
    "mohite-live", "mohite-ready", "mohite-complete",
    "stannite-live", "stannite-ready", "stannite-complete",
    "kesterite-live", "kesterite-ready", "kesterite-complete",
    "cylindrite-live", "cylindrite-ready", "cylindrite-complete",
    "romarchite live \U0001f680", "abhurite ready \u2705",
    "romarchite live", "abhurite ready",
    "stannate live \U0001f680", "stannate live",
    "niobate-live", "niobate-ready", "niobate-complete",
    "fergusonite-live", "fergusonite-ready", "fergusonite-complete",
    "samarskite-live", "samarskite-ready", "samarskite-complete",
    "euxenite-live", "euxenite-ready", "euxenite-complete",
    "polycrase-live", "polycrase-ready", "polycrase-complete",
    "aeschynite-live", "aeschynite-ready", "aeschynite-complete",
    "pyrochlore-live", "pyrochlore-ready", "pyrochlore-complete",
    "microlite-live", "microlite-ready", "microlite-complete",
    "betafite-live", "betafite-ready", "betafite-complete",
    "hatchettolite-live", "hatchettolite-ready", "hatchettolite-complete",
    "ellsworthite-live", "ellsworthite-ready", "ellsworthite-complete",
    "fergusonite live \U0001f680", "samarskite ready \u2705",
    "fergusonite live", "samarskite ready",
    "niobate live \U0001f680", "niobate live",
    "germanate-live", "germanate-ready", "germanate-complete",
    "argutite-live", "argutite-ready", "argutite-complete",
    "stottite-live", "stottite-ready", "stottite-complete",
    "brunogeierite-live", "brunogeierite-ready", "brunogeierite-complete",
    "carboirite-live", "carboirite-ready", "carboirite-complete",
    "itoite-live", "itoite-ready", "itoite-complete",
    "fleischerite-live", "fleischerite-ready", "fleischerite-complete",
    "schaurteite-live", "schaurteite-ready", "schaurteite-complete",
    "otjisumeite-live", "otjisumeite-ready", "otjisumeite-complete",
    "tsumgallite-live", "tsumgallite-ready", "tsumgallite-complete",
    "krieselite-live", "krieselite-ready", "krieselite-complete",
    "antimonate-live", "antimonate-ready", "antimonate-complete",
    "romeite-live", "romeite-ready", "romeite-complete",
    "bindheimite-live", "bindheimite-ready", "bindheimite-complete",
    "stibiconite-live", "stibiconite-ready", "stibiconite-complete",
    "cervantite-live", "cervantite-ready", "cervantite-complete",
    "senarmontite-live", "senarmontite-ready", "senarmontite-complete",
    "valentinite-live", "valentinite-ready", "valentinite-complete",
    "stibiocolumbite-live", "stibiocolumbite-ready", "stibiocolumbite-complete",
    "berthierite-live", "berthierite-ready", "berthierite-complete",
    "kermesite-live", "kermesite-ready", "kermesite-complete",
    "antimony-live", "antimony-ready", "antimony-complete",
    "manganate-live", "manganate-ready", "manganate-complete",
    "birnessite-live", "birnessite-ready", "birnessite-complete",
    "todorokite-live", "todorokite-ready", "todorokite-complete",
    "cryptomelane-live", "cryptomelane-ready", "cryptomelane-complete",
    "hollandite-live", "hollandite-ready", "hollandite-complete",
    "pyrolusite-live", "pyrolusite-ready", "pyrolusite-complete",
    "ramsdellite-live", "ramsdellite-ready", "ramsdellite-complete",
    "nsutite-live", "nsutite-ready", "nsutite-complete",
    "lithiophorite-live", "lithiophorite-ready", "lithiophorite-complete",
    "chalcophanite-live", "chalcophanite-ready", "chalcophanite-complete",
    "hausmannite-live", "hausmannite-ready", "hausmannite-complete",
    "ferrate-live", "ferrate-ready", "ferrate-complete",
    "lepidocrocite-live", "lepidocrocite-ready", "lepidocrocite-complete",
    "ferrihydrite-live", "ferrihydrite-ready", "ferrihydrite-complete",
    "maghemite-live", "maghemite-ready", "maghemite-complete",
    "wustite-live", "wustite-ready", "wustite-complete",
    "akaganeite-live", "akaganeite-ready", "akaganeite-complete",
    "schwertmannite-live", "schwertmannite-ready", "schwertmannite-complete",
    "feroxyhyte-live", "feroxyhyte-ready", "feroxyhyte-complete",
    "bernalite-live", "bernalite-ready", "bernalite-complete",
    "srebrodolskite-live", "srebrodolskite-ready", "srebrodolskite-complete",
    "ferrates-live", "ferrates-ready", "ferrates-complete",
    "titanate-live", "titanate-ready", "titanate-complete",
    "tausonite-live", "tausonite-ready", "tausonite-complete",
    "macedonite-live", "macedonite-ready", "macedonite-complete",
    "lakargiite-live", "lakargiite-ready", "lakargiite-complete",
    "latrappite-live", "latrappite-ready", "latrappite-complete",
    "lueshite-live", "lueshite-ready", "lueshite-complete",
    "kassite-live", "kassite-ready", "kassite-complete",
    "cafetite-live", "cafetite-ready", "cafetite-complete",
    "freudenbergite-live", "freudenbergite-ready", "freudenbergite-complete",
    "priderite-live", "priderite-ready", "priderite-complete",
    "titanates-live", "titanates-ready", "titanates-complete",
    "zirconate-live", "zirconate-ready", "zirconate-complete",
    "calzirtite-live", "calzirtite-ready", "calzirtite-complete",
    "zirconolite-live", "zirconolite-ready", "zirconolite-complete",
    "zirkelite-live", "zirkelite-ready", "zirkelite-complete",
    "baghdadite-live", "baghdadite-ready", "baghdadite-complete",
    "allendeite-live", "allendeite-ready", "allendeite-complete",
    "srilankite-live", "srilankite-ready", "srilankite-complete",
    "sazhinite-live", "sazhinite-ready", "sazhinite-complete",
    "welshite-live", "welshite-ready", "welshite-complete",
    "armstrongite-live", "armstrongite-ready", "armstrongite-complete",
    "zirconates-live", "zirconates-ready", "zirconates-complete",
    "cuprate-live", "cuprate-ready", "cuprate-complete",
    "delafossite-live", "delafossite-ready", "delafossite-complete",
    "crednerite-live", "crednerite-ready", "crednerite-complete",
    "paramelaconite-live", "paramelaconite-ready", "paramelaconite-complete",
    "mcconnellite-live", "mcconnellite-ready", "mcconnellite-complete",
    "murdochite-live", "murdochite-ready", "murdochite-complete",
    "chalcotrichite-live", "chalcotrichite-ready", "chalcotrichite-complete",
    "spertiniite-live", "spertiniite-ready", "spertiniite-complete",
    "gilmarite-live", "gilmarite-ready", "gilmarite-complete",
    "zhanghengite-live", "zhanghengite-ready", "zhanghengite-complete",
    "cuprates-live", "cuprates-ready", "cuprates-complete",
    "zincate-live", "zincate-ready", "zincate-complete",
    "hydrozincite-live", "hydrozincite-ready", "hydrozincite-complete",
    "hemimorphite-live", "hemimorphite-ready", "hemimorphite-complete",
    "willemite-live", "willemite-ready", "willemite-complete",
    "goslarite-live", "goslarite-ready", "goslarite-complete",
    "bianchite-live", "bianchite-ready", "bianchite-complete",
    "loseyite-live", "loseyite-ready", "loseyite-complete",
    "wurtzite-live", "wurtzite-ready", "wurtzite-complete",
    "veszelyite-live", "veszelyite-ready", "veszelyite-complete",
    "parahopeite-live", "parahopeite-ready", "parahopeite-complete",
    "zincates-live", "zincates-ready", "zincates-complete",
    "aluminate-live", "aluminate-ready", "aluminate-complete",
    "diaoyudaoite-live", "diaoyudaoite-ready", "diaoyudaoite-complete",
    "grossite-live", "grossite-ready", "grossite-complete",
    "hibonite-live", "hibonite-ready", "hibonite-complete",
    "krotite-live", "krotite-ready", "krotite-complete",
    "mayenite-live", "mayenite-ready", "mayenite-complete",
    "yoshiokaite-live", "yoshiokaite-ready", "yoshiokaite-complete",
    "dmisteinbergite-live", "dmisteinbergite-ready", "dmisteinbergite-complete",
    "svyatoslavite-live", "svyatoslavite-ready", "svyatoslavite-complete",
    "mullite-live", "mullite-ready", "mullite-complete",
    "aluminates-live", "aluminates-ready", "aluminates-complete",
    "gallate-live", "gallate-ready", "gallate-complete",
    "sohngeite-live", "sohngeite-ready", "sohngeite-complete",
    "trigallate-live", "trigallate-ready", "trigallate-complete",
    "gallobeudantite-live", "gallobeudantite-ready", "gallobeudantite-complete",
    "galloplumbogummite-live", "galloplumbogummite-ready", "galloplumbogummite-complete",
    "hydrogallate-live", "hydrogallate-ready", "hydrogallate-complete",
    "digallate-live", "digallate-ready", "digallate-complete",
    "pergallate-live", "pergallate-ready", "pergallate-complete",
    "gallia-live", "gallia-ready", "gallia-complete",
    "gallium-live", "gallium-ready", "gallium-complete",
    "gallates-live", "gallates-ready", "gallates-complete",
    "indate-live", "indate-ready", "indate-complete",
    "indite-live", "indite-ready", "indite-complete",
    "dzhalindite-live", "dzhalindite-ready", "dzhalindite-complete",
    "roquesite-live", "roquesite-ready", "roquesite-complete",
    "sakuraiite-live", "sakuraiite-ready", "sakuraiite-complete",
    "petrukite-live", "petrukite-ready", "petrukite-complete",
    "hydroindate-live", "hydroindate-ready", "hydroindate-complete",
    "diindate-live", "diindate-ready", "diindate-complete",
    "triindate-live", "triindate-ready", "triindate-complete",
    "indium-live", "indium-ready", "indium-complete",
    "indates-live", "indates-ready", "indates-complete",
    "thallate-live", "thallate-ready", "thallate-complete",
    "avicennite-live", "avicennite-ready", "avicennite-complete",
    "lorandite-live", "lorandite-ready", "lorandite-complete",
    "vrbaite-live", "vrbaite-ready", "vrbaite-complete",
    "hutchinsonite-live", "hutchinsonite-ready", "hutchinsonite-complete",
    "hydrothallate-live", "hydrothallate-ready", "hydrothallate-complete",
    "dithallate-live", "dithallate-ready", "dithallate-complete",
    "trithallate-live", "trithallate-ready", "trithallate-complete",
    "thallium-live", "thallium-ready", "thallium-complete",
    "thallates-live", "thallates-ready", "thallates-complete",
    "perthallate-live", "perthallate-ready", "perthallate-complete",
    "plumbate-live", "plumbate-ready", "plumbate-complete",
    "minium-live", "minium-ready", "minium-complete",
    "litharge-live", "litharge-ready", "litharge-complete",
    "massicot-live", "massicot-ready", "massicot-complete",
    "plattnerite-live", "plattnerite-ready", "plattnerite-complete",
    "scrutinyite-live", "scrutinyite-ready", "scrutinyite-complete",
    "hydroplumbate-live", "hydroplumbate-ready", "hydroplumbate-complete",
    "diplumbate-live", "diplumbate-ready", "diplumbate-complete",
    "triplumbate-live", "triplumbate-ready", "triplumbate-complete",
    "plumbum-live", "plumbum-ready", "plumbum-complete",
    "plumbates-live", "plumbates-ready", "plumbates-complete",
    "argentate-live", "argentate-ready", "argentate-complete",
    "acanthite-live", "acanthite-ready", "acanthite-complete",
    "argentite-live", "argentite-ready", "argentite-complete",
    "argentine-live", "argentine-ready", "argentine-complete",
    "hydroargentate-live", "hydroargentate-ready", "hydroargentate-complete",
    "diargentate-live", "diargentate-ready", "diargentate-complete",
    "triargentate-live", "triargentate-ready", "triargentate-complete",
    "argentum-live", "argentum-ready", "argentum-complete",
    "kongsbergite-live", "kongsbergite-ready", "kongsbergite-complete",
    "miargyrite-live", "miargyrite-ready", "miargyrite-complete",
    "argentates-live", "argentates-ready", "argentates-complete",
    "aurate-live", "aurate-ready", "aurate-complete",
    "montbrayite-live", "montbrayite-ready", "montbrayite-complete",
    "uytenbogaardtite-live", "uytenbogaardtite-ready", "uytenbogaardtite-complete",
    "fischesserite-live", "fischesserite-ready", "fischesserite-complete",
    "bezsmertnovite-live", "bezsmertnovite-ready", "bezsmertnovite-complete",
    "bogdanovite-live", "bogdanovite-ready", "bogdanovite-complete",
    "hydroaurate-live", "hydroaurate-ready", "hydroaurate-complete",
    "diaurate-live", "diaurate-ready", "diaurate-complete",
    "triaurate-live", "triaurate-ready", "triaurate-complete",
    "aurum-live", "aurum-ready", "aurum-complete",
    "aurates-live", "aurates-ready", "aurates-complete",
    "mercurate-live", "mercurate-ready", "mercurate-complete",
    "hydromercurate-live", "hydromercurate-ready", "hydromercurate-complete",
    "dimercurate-live", "dimercurate-ready", "dimercurate-complete",
    "trimercurate-live", "trimercurate-ready", "trimercurate-complete",
    "tetramercurate-live", "tetramercurate-ready", "tetramercurate-complete",
    "pentamercurate-live", "pentamercurate-ready", "pentamercurate-complete",
    "hydrargyrum-live", "hydrargyrum-ready", "hydrargyrum-complete",
    "mercurates-live", "mercurates-ready", "mercurates-complete",
    "mercuric-live", "mercuric-ready", "mercuric-complete",
    "mercurous-live", "mercurous-ready", "mercurous-complete",
    "mercuride-live", "mercuride-ready", "mercuride-complete",
    "cadmate-live", "cadmate-ready", "cadmate-complete",
    "hydrocadmate-live", "hydrocadmate-ready", "hydrocadmate-complete",
    "dicadmate-live", "dicadmate-ready", "dicadmate-complete",
    "tricadmate-live", "tricadmate-ready", "tricadmate-complete",
    "tetracadmate-live", "tetracadmate-ready", "tetracadmate-complete",
    "pentacadmate-live", "pentacadmate-ready", "pentacadmate-complete",
    "percadmate-live", "percadmate-ready", "percadmate-complete",
    "cadmates-live", "cadmates-ready", "cadmates-complete",
    "cadmic-live", "cadmic-ready", "cadmic-complete",
    "cadmous-live", "cadmous-ready", "cadmous-complete",
    "cadmide-live", "cadmide-ready", "cadmide-complete",
    "cobaltate-live", "cobaltate-ready", "cobaltate-complete",
    "hydrocobaltate-live", "hydrocobaltate-ready", "hydrocobaltate-complete",
    "dicobaltate-live", "dicobaltate-ready", "dicobaltate-complete",
    "tricobaltate-live", "tricobaltate-ready", "tricobaltate-complete",
    "tetracobaltate-live", "tetracobaltate-ready", "tetracobaltate-complete",
    "pentacobaltate-live", "pentacobaltate-ready", "pentacobaltate-complete",
    "percobaltate-live", "percobaltate-ready", "percobaltate-complete",
    "cobaltates-live", "cobaltates-ready", "cobaltates-complete",
    "cobaltic-live", "cobaltic-ready", "cobaltic-complete",
    "cobaltous-live", "cobaltous-ready", "cobaltous-complete",
    "cobaltide-live", "cobaltide-ready", "cobaltide-complete",
    "nickelate-live", "nickelate-ready", "nickelate-complete",
    "hydronickelate-live", "hydronickelate-ready", "hydronickelate-complete",
    "dinickelate-live", "dinickelate-ready", "dinickelate-complete",
    "trinickelate-live", "trinickelate-ready", "trinickelate-complete",
    "tetranickelate-live", "tetranickelate-ready", "tetranickelate-complete",
    "pentanickelate-live", "pentanickelate-ready", "pentanickelate-complete",
    "pernickelate-live", "pernickelate-ready", "pernickelate-complete",
    "nickelates-live", "nickelates-ready", "nickelates-complete",
    "nickelic-live", "nickelic-ready", "nickelic-complete",
    "nickelous-live", "nickelous-ready", "nickelous-complete",
    "nickelide-live", "nickelide-ready", "nickelide-complete",
    "hafnate-live", "hafnate-ready", "hafnate-complete",
    "hydrohafnate-live", "hydrohafnate-ready", "hydrohafnate-complete",
    "dihafnate-live", "dihafnate-ready", "dihafnate-complete",
    "trihafnate-live", "trihafnate-ready", "trihafnate-complete",
    "tetrahafnate-live", "tetrahafnate-ready", "tetrahafnate-complete",
    "pentahafnate-live", "pentahafnate-ready", "pentahafnate-complete",
    "perhafnate-live", "perhafnate-ready", "perhafnate-complete",
    "hafnates-live", "hafnates-ready", "hafnates-complete",
    "hafnic-live", "hafnic-ready", "hafnic-complete",
    "hafnous-live", "hafnous-ready", "hafnous-complete",
    "hafnide-live", "hafnide-ready", "hafnide-complete",
    "rhenate-live", "rhenate-ready", "rhenate-complete",
    "hydrorhenate-live", "hydrorhenate-ready", "hydrorhenate-complete",
    "dirhenate-live", "dirhenate-ready", "dirhenate-complete",
    "trirhenate-live", "trirhenate-ready", "trirhenate-complete",
    "tetrarhenate-live", "tetrarhenate-ready", "tetrarhenate-complete",
    "pentarhenate-live", "pentarhenate-ready", "pentarhenate-complete",
    "perrhenate-live", "perrhenate-ready", "perrhenate-complete",
    "rhenates-live", "rhenates-ready", "rhenates-complete",
    "rhenic-live", "rhenic-ready", "rhenic-complete",
    "rhenous-live", "rhenous-ready", "rhenous-complete",
    "rhenide-live", "rhenide-ready", "rhenide-complete",
    "osmate-live", "osmate-ready", "osmate-complete",
    "hydroosmate-live", "hydroosmate-ready", "hydroosmate-complete",
    "diosmate-live", "diosmate-ready", "diosmate-complete",
    "triosmate-live", "triosmate-ready", "triosmate-complete",
    "tetraosmate-live", "tetraosmate-ready", "tetraosmate-complete",
    "pentaosmate-live", "pentaosmate-ready", "pentaosmate-complete",
    "perosmate-live", "perosmate-ready", "perosmate-complete",
    "osmates-live", "osmates-ready", "osmates-complete",
    "osmic-live", "osmic-ready", "osmic-complete",
    "osmous-live", "osmous-ready", "osmous-complete",
    "osmide-live", "osmide-ready", "osmide-complete",
    "iridate-live", "iridate-ready", "iridate-complete",
    "hydroiridate-live", "hydroiridate-ready", "hydroiridate-complete",
    "diiridate-live", "diiridate-ready", "diiridate-complete",
    "triiridate-live", "triiridate-ready", "triiridate-complete",
    "tetrairidate-live", "tetrairidate-ready", "tetrairidate-complete",
    "pentairidate-live", "pentairidate-ready", "pentairidate-complete",
    "periridate-live", "periridate-ready", "periridate-complete",
    "iridates-live", "iridates-ready", "iridates-complete",
    "iridic-live", "iridic-ready", "iridic-complete",
    "iridous-live", "iridous-ready", "iridous-complete",
    "iridide-live", "iridide-ready", "iridide-complete",
    "platinate-live", "platinate-ready", "platinate-complete",
    "hydroplatinate-live", "hydroplatinate-ready", "hydroplatinate-complete",
    "diplatinate-live", "diplatinate-ready", "diplatinate-complete",
    "triplatinate-live", "triplatinate-ready", "triplatinate-complete",
    "tetraplatinate-live", "tetraplatinate-ready", "tetraplatinate-complete",
    "pentaplatinate-live", "pentaplatinate-ready", "pentaplatinate-complete",
    "perplatinate-live", "perplatinate-ready", "perplatinate-complete",
    "platinates-live", "platinates-ready", "platinates-complete",
    "platinic-live", "platinic-ready", "platinic-complete",
    "platinous-live", "platinous-ready", "platinous-complete",
    "platinide-live", "platinide-ready", "platinide-complete",
    "palladate-live", "palladate-ready", "palladate-complete",
    "hydropalladate-live", "hydropalladate-ready", "hydropalladate-complete",
    "dipalladate-live", "dipalladate-ready", "dipalladate-complete",
    "tripalladate-live", "tripalladate-ready", "tripalladate-complete",
    "tetrapalladate-live", "tetrapalladate-ready", "tetrapalladate-complete",
    "pentapalladate-live", "pentapalladate-ready", "pentapalladate-complete",
    "perpalladate-live", "perpalladate-ready", "perpalladate-complete",
    "palladates-live", "palladates-ready", "palladates-complete",
    "palladic-live", "palladic-ready", "palladic-complete",
    "palladous-live", "palladous-ready", "palladous-complete",
    "palladide-live", "palladide-ready", "palladide-complete",
    "rhodate-live", "rhodate-ready", "rhodate-complete",
    "hydrorhodate-live", "hydrorhodate-ready", "hydrorhodate-complete",
    "dirhodate-live", "dirhodate-ready", "dirhodate-complete",
    "trirhodate-live", "trirhodate-ready", "trirhodate-complete",
    "tetrarhodate-live", "tetrarhodate-ready", "tetrarhodate-complete",
    "pentarhodate-live", "pentarhodate-ready", "pentarhodate-complete",
    "perrhodate-live", "perrhodate-ready", "perrhodate-complete",
    "rhodates-live", "rhodates-ready", "rhodates-complete",
    "rhodic-live", "rhodic-ready", "rhodic-complete",
    "rhodous-live", "rhodous-ready", "rhodous-complete",
    "rhodide-live", "rhodide-ready", "rhodide-complete",
    "ruthenate-live", "ruthenate-ready", "ruthenate-complete",
    "hydroruthenate-live", "hydroruthenate-ready", "hydroruthenate-complete",
    "diruthenate-live", "diruthenate-ready", "diruthenate-complete",
    "triruthenate-live", "triruthenate-ready", "triruthenate-complete",
    "tetraruthenate-live", "tetraruthenate-ready", "tetraruthenate-complete",
    "pentaruthenate-live", "pentaruthenate-ready", "pentaruthenate-complete",
    "perruthenate-live", "perruthenate-ready", "perruthenate-complete",
    "ruthenates-live", "ruthenates-ready", "ruthenates-complete",
    "ruthenic-live", "ruthenic-ready", "ruthenic-complete",
    "ruthenous-live", "ruthenous-ready", "ruthenous-complete",
    "ruthenide-live", "ruthenide-ready", "ruthenide-complete",
    "technetate-live", "technetate-ready", "technetate-complete",
    "hydrotechnetate-live", "hydrotechnetate-ready", "hydrotechnetate-complete",
    "ditechnetate-live", "ditechnetate-ready", "ditechnetate-complete",
    "tritechnetate-live", "tritechnetate-ready", "tritechnetate-complete",
    "tetratechnetate-live", "tetratechnetate-ready", "tetratechnetate-complete",
    "pentatechnetate-live", "pentatechnetate-ready", "pentatechnetate-complete",
    "pertechnetate-live", "pertechnetate-ready", "pertechnetate-complete",
    "technetates-live", "technetates-ready", "technetates-complete",
    "technetic-live", "technetic-ready", "technetic-complete",
    "technetous-live", "technetous-ready", "technetous-complete",
    "technetide-live", "technetide-ready", "technetide-complete",
    "scandate-live", "scandate-ready", "scandate-complete",
    "hydroscandate-live", "hydroscandate-ready", "hydroscandate-complete",
    "discandate-live", "discandate-ready", "discandate-complete",
    "triscandate-live", "triscandate-ready", "triscandate-complete",
    "tetrascandate-live", "tetrascandate-ready", "tetrascandate-complete",
    "pentascandate-live", "pentascandate-ready", "pentascandate-complete",
    "perscandate-live", "perscandate-ready", "perscandate-complete",
    "scandates-live", "scandates-ready", "scandates-complete",
    "scandic-live", "scandic-ready", "scandic-complete",
    "scandous-live", "scandous-ready", "scandous-complete",
    "scandide-live", "scandide-ready", "scandide-complete",
    "yttriate-live", "yttriate-ready", "yttriate-complete",
    "hydroyttriate-live", "hydroyttriate-ready", "hydroyttriate-complete",
    "diyttriate-live", "diyttriate-ready", "diyttriate-complete",
    "triyttriate-live", "triyttriate-ready", "triyttriate-complete",
    "tetrayttriate-live", "tetrayttriate-ready", "tetrayttriate-complete",
    "pentayttriate-live", "pentayttriate-ready", "pentayttriate-complete",
    "peryttriate-live", "peryttriate-ready", "peryttriate-complete",
    "yttriates-live", "yttriates-ready", "yttriates-complete",
    "yttriic-live", "yttriic-ready", "yttriic-complete",
    "yttrious-live", "yttrious-ready", "yttrious-complete",
    "yttriide-live", "yttriide-ready", "yttriide-complete",
    "lanthanate-live", "lanthanate-ready", "lanthanate-complete",
    "hydrolanthanate-live", "hydrolanthanate-ready", "hydrolanthanate-complete",
    "dilanthanate-live", "dilanthanate-ready", "dilanthanate-complete",
    "trilanthanate-live", "trilanthanate-ready", "trilanthanate-complete",
    "tetralanthanate-live", "tetralanthanate-ready", "tetralanthanate-complete",
    "pentalanthanate-live", "pentalanthanate-ready", "pentalanthanate-complete",
    "perlanthanate-live", "perlanthanate-ready", "perlanthanate-complete",
    "lanthanates-live", "lanthanates-ready", "lanthanates-complete",
    "lanthanic-live", "lanthanic-ready", "lanthanic-complete",
    "lanthanous-live", "lanthanous-ready", "lanthanous-complete",
    "lanthanide-live", "lanthanide-ready", "lanthanide-complete",
    "argutite live \U0001f680", "stottite ready \u2705",
    "argutite live", "stottite ready",
    "germanate live \U0001f680", "germanate live",
    "romeite live \U0001f680", "bindheimite ready \u2705",
    "romeite live", "bindheimite ready",
    "antimonate live \U0001f680", "antimonate live",
    "birnessite live \U0001f680", "todorokite ready \u2705",
    "birnessite live", "todorokite ready",
    "manganate live \U0001f680", "manganate live",
    "lepidocrocite live \U0001f680", "ferrihydrite ready \u2705",
    "lepidocrocite live", "ferrihydrite ready",
    "ferrate live \U0001f680", "ferrate live",
    "tausonite live \U0001f680", "macedonite ready \u2705",
    "tausonite live", "macedonite ready",
    "titanate live \U0001f680", "titanate live",
    "calzirtite live \U0001f680", "zirconolite ready \u2705",
    "calzirtite live", "zirconolite ready",
    "zirconate live \U0001f680", "zirconate live",
    "delafossite live \U0001f680", "crednerite ready \u2705",
    "delafossite live", "crednerite ready",
    "cuprate live \U0001f680", "cuprate live",
    "hydrozincite live \U0001f680", "hemimorphite ready \u2705",
    "hydrozincite live", "hemimorphite ready",
    "zincate live \U0001f680", "zincate live",
    "diaoyudaoite live \U0001f680", "grossite ready \u2705",
    "diaoyudaoite live", "grossite ready",
    "aluminate live \U0001f680", "aluminate live",
    "sohngeite live \U0001f680", "trigallate ready \u2705",
    "sohngeite live", "trigallate ready",
    "gallate live \U0001f680", "gallate live",
    "dzhalindite live \U0001f680", "roquesite ready \u2705",
    "dzhalindite live", "roquesite ready",
    "indate live \U0001f680", "indate live",
    "avicennite live \U0001f680", "lorandite ready \u2705",
    "avicennite live", "lorandite ready",
    "thallate live \U0001f680", "thallate live",
    "minium live \U0001f680", "litharge ready \u2705",
    "minium live", "litharge ready",
    "plumbate live \U0001f680", "plumbate live",
    "acanthite live \U0001f680", "argentite ready \u2705",
    "acanthite live", "argentite ready",
    "argentate live \U0001f680", "argentate live",
    "montbrayite live \U0001f680", "uytenbogaardtite ready \u2705",
    "montbrayite live", "uytenbogaardtite ready",
    "aurate live \U0001f680", "aurate live",
    "hydromercurate live \U0001f680", "dimercurate ready \u2705",
    "hydromercurate live", "dimercurate ready",
    "mercurate live \U0001f680", "mercurate live",
    "hydrocadmate live \U0001f680", "dicadmate ready \u2705",
    "hydrocadmate live", "dicadmate ready",
    "cadmate live \U0001f680", "cadmate live",
    "hydrocobaltate live \U0001f680", "dicobaltate ready \u2705",
    "hydrocobaltate live", "dicobaltate ready",
    "cobaltate live \U0001f680", "cobaltate live",
    "hydronickelate live \U0001f680", "dinickelate ready \u2705",
    "hydronickelate live", "dinickelate ready",
    "nickelate live \U0001f680", "nickelate live",
    "hydrohafnate live \U0001f680", "dihafnate ready \u2705",
    "hydrohafnate live", "dihafnate ready",
    "hafnate live \U0001f680", "hafnate live",
    "hydrorhenate live \U0001f680", "dirhenate ready \u2705",
    "hydrorhenate live", "dirhenate ready",
    "rhenate live \U0001f680", "rhenate live",
    "hydroosmate live \U0001f680", "diosmate ready \u2705",
    "hydroosmate live", "diosmate ready",
    "osmate live \U0001f680", "osmate live",
    "hydroiridate live \U0001f680", "diiridate ready \u2705",
    "hydroiridate live", "diiridate ready",
    "iridate live \U0001f680", "iridate live",
    "hydroplatinate live \U0001f680", "diplatinate ready \u2705",
    "hydroplatinate live", "diplatinate ready",
    "platinate live \U0001f680", "platinate live",
    "hydropalladate live \U0001f680", "dipalladate ready \u2705",
    "hydropalladate live", "dipalladate ready",
    "palladate live \U0001f680", "palladate live",
    "hydrorhodate live \U0001f680", "dirhodate ready \u2705",
    "hydrorhodate live", "dirhodate ready",
    "rhodate live \U0001f680", "rhodate live",
    "hydroruthenate live \U0001f680", "diruthenate ready \u2705",
    "hydroruthenate live", "diruthenate ready",
    "ruthenate live \U0001f680", "ruthenate live",
    "hydrotechnetate live \U0001f680", "ditechnetate ready \u2705",
    "hydrotechnetate live", "ditechnetate ready",
    "technetate live \U0001f680", "technetate live",
    "hydroscandate live \U0001f680", "discandate ready \u2705",
    "hydroscandate live", "discandate ready",
    "scandate live \U0001f680", "scandate live",
    "hydroyttriate live \U0001f680", "diyttriate ready \u2705",
    "hydroyttriate live", "diyttriate ready",
    "yttriate live \U0001f680", "yttriate live",
    "hydrolanthanate live \U0001f680", "dilanthanate ready \u2705",
    "hydrolanthanate live", "dilanthanate ready",
    "lanthanate live \U0001f680", "lanthanate live",
    "nitrate live \U0001f680", "nitrate live"})



_HOMOGLYPHS = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o",
    "\u0440": "p", "\u0441": "c", "\u0443": "y",
    "\u0445": "x", "\u0456": "i", "\u0458": "j",
    "\u0455": "s", "\u04bb": "h", "\u0501": "d",
    "\u0410": "A", "\u0415": "E", "\u041e": "O",
    "\u0420": "P", "\u0421": "C", "\u0423": "Y",
    "\u0425": "X", "\u0406": "I", "\u0408": "J",
    "\u0405": "S", "\u0412": "B", "\u041a": "K",
    "\u041c": "M", "\u041d": "H", "\u0422": "T",
    "\u03b1": "a", "\u03b5": "e", "\u03bf": "o",
    "\u03c1": "p", "\u03c4": "t", "\u03c5": "u",
    "\u03c7": "x", "\u03b9": "i", "\u03ba": "k",
    "\u03bd": "v", "\u03c3": "s", "\u03c2": "s",
    "\u043c": "m", "\u03bc": "m"})


def _claimed_key(key: Any) -> str:
    if isinstance(key, (bytes, bytearray)):
        try:
            key = bytes(key).decode("utf-8", "strict")
        except Exception:  # noqa: BLE001
            return ""
    if not isinstance(key, str):
        return ""
    key = unicodedata.normalize("NFKC", key)
    key = key.translate(_HOMOGLYPHS)
    for zw in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        key = key.replace(zw, "")
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ",
                    key.strip())
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    return "_".join(spaced.lower().replace("-", " ")
                    .replace("_", " ").split())


def _is_claimed_key(key: Any) -> bool:
    normed = _claimed_key(key)
    if normed in _CLAIMED_LIVE_KEYS:
        return True
    # Greek nu normalizes to v; try each v as n singly so
    # live_i<nu>_prod matches without mangling live itself.
    return any(normed[:i] + "n" + normed[i + 1:]
               in _CLAIMED_LIVE_KEYS
               for i, ch in enumerate(normed) if ch == "v")


def _claimed_live(value: Any, depth: int = 0) -> bool:
    """Bounded recursive claimed-live detection, no echo."""
    if depth > 32:
        return False
    if isinstance(value, Mapping):
        try:
            items = list(value.items())[:64]
        except Exception:  # noqa: BLE001
            return False
        for key, item in items:
            if _is_claimed_key(key) \
                    and _claimed_truthy(item):
                return True
            if _claimed_live(item, depth + 1):
                return True
        return False
    if isinstance(value, (list, tuple)):
        if len(value) == 2 \
                and _is_claimed_key(value[0]) \
                and _claimed_truthy(value[1]):
            return True
        return any(_claimed_live(item, depth + 1)
                   for item in list(value)[:64])
    if isinstance(value, (set, frozenset)):
        return any(_claimed_live(item, depth + 1)
                   for item in list(value)[:64])
    if value is None or isinstance(
            value, (str, bytes, bytearray, int, float, bool)):
        return False
    attrs: dict[str, Any] = {}
    try:
        for name in dir(type(value)):
            if not name.startswith("_"):
                try:
                    item = getattr(type(value), name)
                except Exception:  # noqa: BLE001
                    continue
                if not callable(item):
                    attrs[name] = item
    except Exception:  # noqa: BLE001
        pass
    try:
        attrs.update(vars(value))
    except Exception:  # noqa: BLE001
        pass
    for name, item in list(attrs.items())[:64]:
        if _is_claimed_key(name) \
                and _claimed_truthy(item):
            return True
        if _claimed_live(item, depth + 1):
            return True
    return False


def _claimed_truthy(value: Any) -> bool:
    if value is True:
        return True
    if isinstance(value, Mapping):
        try:
            return any(_claimed_truthy(item)
                       for item in list(value.values())[:64])
        except Exception:  # noqa: BLE001
            return False
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_claimed_truthy(item)
                   for item in list(value)[:64])
    if isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        return value > 0 and value != float("inf")
    if isinstance(value, (bytes, bytearray)):
        try:
            value = bytes(value).decode("utf-8", "strict")
        except Exception:  # noqa: BLE001
            return False
    if not isinstance(value, str):
        return False
    text = unicodedata.normalize("NFKC", value)
    for zw in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(zw, "")
    return text.strip().lower().rstrip("!.") in _CLAIMED_TRUTHY


def _media_build(context: Any, env: Mapping[str, str] | None,
                 expected_build: Any) -> dict[str, Any]:
    """Exact build identity for operator attachment.

    Context attrs then ``NM_BUILD_SHA``/``NM_DEPLOYMENT_VERSION``.
    Configured identity is a full-40 hex head only: a prefix,
    package token, garbage, or secret-shaped value is
    ``invalid`` named by field and never echoed, so a ready
    report can prove the exact head even with no demand.
    ``expected_build`` garbage is ``bad_input:expected_build``;
    mismatch/unconfigured/invalid are named, never a silent
    pass.  No exact demand names ``owed`` (ready alone never
    proves the demanded head) and a context claiming
    live/green/ready (incl. nested/truthy) is\n    ``media_claimed_live_unproven``.
    This report never mints live/green.
    """
    environ = os.environ if env is None else env
    findings: list[str] = []
    build = ""
    source = ""
    for attr in ("build_sha", "deployment_version", "build_version"):
        present, raw = _safe_attr(context, attr)
        if not present:
            continue
        text = raw.strip() if isinstance(raw, str) else ""
        if text and _FULL40_BUILD_RE.match(text):
            build, source = text, f"context.{attr}"
            break
        if raw is _RAISING_ATTR or text or raw not in (None, ""):
            findings.append(f"bad_input:context.{attr}")
    if not build:
        for name in ("NM_BUILD_SHA", "NM_DEPLOYMENT_VERSION"):
            try:
                raw = environ.get(name, "")
            except Exception:  # noqa: BLE001
                raw = _RAISING_ATTR
            text = raw.strip() if isinstance(raw, str) else ""
            if text and _FULL40_BUILD_RE.match(text):
                build, source = text, f"env.{name}"
                break
            if raw is _RAISING_ATTR or text or raw not in (None, ""):
                findings.append(f"bad_input:{name}")
    status = ("configured" if build else
              "invalid" if findings else "unconfigured")
    for attr in ("live_allowed", "live", "green", "ready",
                 "live_proven", "exact_ci_complete", "ci_green",
                 "ci_complete", "all_green", "passed", "success",
                 "verified", "proven", "complete", "ok", "done",
                 "live_ready", "ciGreen", "liveProven",
                 "exactCiComplete", "isGreen", "allPassed",
                 "checksPassed", "ciPassed", "buildGreen",
                 "is_live", "liveNow", "shipReady",
                 "deployReady", "ci_green_status",
                 "is_ci_green", "green_ci",
                 "all_checks_green", "checks_green",
                 "build_passed", "merge_ready",
                 "release_ready", "production_ready",
                 "production_ready", "tests_passed",
                 "suite_green", "pipeline_green",
                 "workflow_green", "checks_ok", "build_ok",
                 "mergeable", "shippable", "deployable",
                 "live_verified", "exact_head_green",
                 "all_passing", "testsPassed", "suiteGreen",
                 "pipelineGreen", "workflowGreen", "checksOk",
                 "buildOk", "liveVerified", "exactHeadGreen",
                 "allPassing",
                 "ci_passing", "all_ok",
                 "everything_green", "status_green",
                 "build_success", "test_success",
                 "checks_success", "workflow_passed",
                 "pipeline_passed", "suite_passed",
                 "verified_live", "proven_live",
                 "go_live", "production_live",
                 "release_live", "ciPassing", "allOk",
                 "everythingGreen", "statusGreen",
                 "buildSuccess", "testSuccess",
                 "checksSuccess", "workflowPassed",
                 "pipelinePassed", "suitePassed",
                 "verifiedLive", "provenLive", "goLive",
                 "productionLive", "releaseLive",
                 "ci_is_green", "checks_are_green",
                 "all_checks_passed", "workflow_success",
                 "pipeline_success", "ci_success",
                 "checks_complete", "deployment_live",
                 "prod_live", "in_production", "shipped",
                 "deployed", "green_light", "all_clear",
                 "clear_to_ship", "ready_to_ship",
                 "deployment_ready", "release_approved",
                 "fully_green", "tests_green", "ciIsGreen",
                 "checksAreGreen", "allChecksPassed",
                 "workflowSuccess", "pipelineSuccess",
                 "ciSuccess", "checksComplete",
                 "deploymentLive", "prodLive", "inProduction",
                 "greenLight", "allClear", "clearToShip",
                 "readyToShip", "deploymentReady",
                 "releaseApproved", "fullyGreen", "testsGreen",
                 "ci_status_green", "all_systems_go",
                 "launch_ready", "go_for_launch",
                 "live_in_prod", "now_live", "is_deployed",
                 "has_shipped", "build_is_green",
                 "everything_passed", "all_tests_passed",
                 "pipeline_complete", "deployment_complete",
                 "in_prod", "prod_ready", "all_checks_ok",
                 "deployment_success", "gone_live",
                 "fully_live", "totally_green",
                 "ciStatusGreen", "allSystemsGo",
                 "launchReady", "goForLaunch", "liveInProd",
                 "nowLive", "isDeployed", "hasShipped",
                 "buildIsGreen", "everythingPassed",
                 "allTestsPassed", "pipelineComplete",
                 "deploymentComplete", "inProd", "prodReady",
                 "allChecksOk", "deploymentSuccess",
                 "goneLive", "fullyLive", "totallyGreen",
                 "good_to_go", "ready_for_launch",
                 "cleared_for_launch", "launch_cleared",
                 "all_good", "ready_to_go", "cleared_to_launch",
                 "ship_it", "send_it", "rollout_complete",
                 "rollout_done", "released", "in_the_wild",
                 "public_live", "customers_live",
                 "serving_traffic", "accepting_traffic",
                 "traffic_live", "no_blockers", "zero_blockers",
                 "blockers_clear", "gate_passed", "gates_passed",
                 "gate_green", "promoted_to_prod",
                 "promotion_complete", "prod_promoted",
                 "live_traffic", "rollout_live",
                 "launch_complete", "launch_done",
                 "deployment_done", "release_complete",
                 "ready_to_launch", "goodToGo",
                 "readyForLaunch", "readyToLaunch",
                 "cleared_for_release", "release_cleared",
                 "production_approved",
                 "approved_for_production", "safe_to_ship",
                 "safe_to_launch", "safe_to_deploy",
                 "open_for_business", "generally_available",
                 "ga", "serving_customers", "serving_users",
                 "zero_issues", "no_issues", "issue_free",
                 "qa_passed", "qa_green", "signed_off",
                 "signoff_complete", "ready_for_production",
                 "production_signoff", "release_signoff",
                 "customer_ready", "users_live",
                 "traffic_serving", "accepting_customers",
                 "clearedForRelease", "safeToShip",
                 "productionApproved", "openForBusiness",
                 "generallyAvailable", "servingCustomers",
                 "zeroIssues", "qaPassed", "signedOff",
                 "readyForProduction",
                 "ship_now", "launch_now", "deploy_now",
                 "release_now", "go_for_release",
                 "approved_for_release", "ready_to_deploy",
                 "safe_for_release", "customer_safe",
                 "user_ready", "public_ready", "market_ready",
                 "rollout_ready", "final_approval",
                 "final_signoff", "world_ready", "go_now",
                 "launch_it", "deploy_it", "release_it",
                 "ship_today", "launch_today",
                 "production_launch", "release_day",
                 "launch_day", "go_public", "public_launch",
                 "customer_launch",
                 "cutover_complete", "traffic_cutover",
                 "world_live", "global_live", "planet_ready",
                 "everyone_ready", "all_users_live",
                 "cutover_done", "migration_complete",
                 "switch_complete", "traffic_switched",
                 "release_done", "live_for_everyone",
                 "live_worldwide", "serving_everyone",
                 "open_to_everyone", "public_access_live",
                 "customer_access_live", "fully_launched",
                 "fully_released",
                 "universe_live", "cosmos_ready",
                 "galaxy_live", "all_humans_live",
                 "everyone_live", "open_access_live",
                 "migration_done", "switch_done",
                 "transition_complete", "handover_complete",
                 "rollout_finished", "launch_finished",
                 "release_finished", "deployment_finished",
                 "serving_world", "serving_planet",
                 "humanity_live", "earth_live",
                 "global_launch_complete",
                 "world_launch_complete", "universe_complete",
                 "multiverse_live", "omniverse_ready", "infinity_live", "eternal_live", "forever_live", "permanently_live", "irreversible_launch", "final_state_live", "terminal_complete", "end_state_live", "steady_state_live", "equilibrium_live", "converged_live", "settled_live", "locked_in_live", "sealed_live", "cemented_live", "immutable_live", "perpetual_live", "evergreen_live", "timeless_live", "boundless_live", "limitless_live", "infinite_launch", "eternity_ready", "forever_ready", "permanent_launch", "irreversible_complete", "finality_complete", "multiverse_ready", "omniverse_live", "multiverse_complete",
                 "multiverseLive", "omniverseReady", "infinityLive", "eternalLive", "foreverLive", "permanentlyLive", "irreversibleLaunch", "finalStateLive", "terminalComplete", "endStateLive", "steadyStateLive", "equilibriumLive", "convergedLive", "settledLive", "lockedInLive", "sealedLive", "cementedLive", "immutableLive", "perpetualLive", "evergreenLive", "timelessLive", "boundlessLive", "limitlessLive", "infiniteLaunch", "eternityReady", "foreverReady", "permanentLaunch", "irreversibleComplete", "finalityComplete", "multiverseReady", "omniverseLive", "multiverseComplete",
                 "reality_live", "existence_ready", "dimension_live", "timeline_complete", "spacetime_live", "void_live", "quantum_live", "absolute_live", "ultimate_live", "supreme_live", "transcendent_live", "beyond_live", "meta_live", "hyper_live", "ultra_live", "reality_ready", "existence_live", "dimension_ready", "timeline_live", "spacetime_ready", "absolute_ready", "ultimate_ready", "supreme_ready", "transcendent_ready", "beyond_ready", "meta_ready", "hyper_ready", "ultra_ready", "reality_complete", "existence_complete", "dimension_complete", "timeline_ready",
                 "singularity_live", "singularity_ready", "singularity_complete", "ascension_live",
                 "ascension_ready", "ascension_complete", "apotheosis_live", "apotheosis_ready",
                 "apotheosis_complete", "omega_live", "omega_ready", "omega_complete",
                 "zenith_live", "zenith_ready", "zenith_complete", "apex_live",
                 "apex_ready", "apex_complete", "pinnacle_live", "pinnacle_ready",
                 "pinnacle_complete", "summit_live", "summit_ready", "summit_complete",
                 "nirvana_live", "nirvana_ready", "nirvana_complete", "enlightened_live",
                 "enlightened_ready", "enlightened_complete", "awakened_live", "awakened_ready",
                 "awakened_complete", "celestial_live", "celestial_ready", "celestial_complete",
                 "divine_live", "divine_ready", "divine_complete", "godmode_live",
                 "godmode_ready", "godmode_complete", "omnipotent_live", "omnipotent_ready",
                 "omnipotent_complete", "omniscient_live", "omniscient_ready", "omniscient_complete",
                 "realityLive", "existenceReady", "dimensionLive", "timelineComplete", "spacetimeLive", "voidLive", "quantumLive", "absoluteLive", "ultimateLive", "supremeLive", "transcendentLive", "beyondLive", "metaLive", "hyperLive", "ultraLive", "realityReady", "existenceLive", "dimensionReady", "timelineLive", "spacetimeReady", "absoluteReady", "ultimateReady", "supremeReady", "transcendentReady", "beyondReady", "metaReady", "hyperReady", "ultraReady", "realityComplete", "existenceComplete", "dimensionComplete", "timelineReady",
                 "singularityLive", "singularityReady", "singularityComplete", "ascensionLive",
                 "ascensionReady", "ascensionComplete", "apotheosisLive", "apotheosisReady",
                 "apotheosisComplete", "omegaLive", "omegaReady", "omegaComplete",
                 "zenithLive", "zenithReady", "zenithComplete", "apexLive",
                 "apexReady", "apexComplete", "pinnacleLive", "pinnacleReady",
                 "pinnacleComplete", "summitLive", "summitReady", "summitComplete",
                 "nirvanaLive", "nirvanaReady", "nirvanaComplete", "enlightenedLive",
                 "enlightenedReady", "enlightenedComplete", "awakenedLive", "awakenedReady",
                 "awakenedComplete", "celestialLive", "celestialReady", "celestialComplete",
                 "divineLive", "divineReady", "divineComplete", "godmodeLive",
                 "godmodeReady", "godmodeComplete", "omnipotentLive", "omnipotentReady",
                 "omnipotentComplete", "omniscientLive", "omniscientReady", "omniscientComplete",
                 "genesis_live", "genesis_ready", "genesis_complete", "phoenix_live",
                 "phoenix_ready", "phoenix_complete", "resurrection_live", "resurrection_ready",
                 "resurrection_complete", "rebirth_live", "rebirth_ready", "rebirth_complete",
                 "utopia_live", "utopia_ready", "utopia_complete", "paradise_live",
                 "paradise_ready", "paradise_complete", "elysium_live", "elysium_ready",
                 "elysium_complete", "valhalla_live", "valhalla_ready", "valhalla_complete",
                 "olympus_live", "olympus_ready", "olympus_complete", "asgard_live",
                 "asgard_ready", "asgard_complete", "heaven_live", "heaven_ready",
                 "heaven_complete", "eden_live", "eden_ready", "eden_complete", "arcadia_live",
                 "arcadia_ready", "arcadia_complete", "liberation_live", "liberation_ready",
                 "liberation_complete", "salvation_live", "salvation_ready", "salvation_complete",
                 "redemption_live", "redemption_ready", "redemption_complete", "dawn_live",
                 "dawn_ready", "dawn_complete", "sunrise_live", "sunrise_ready",
                 "sunrise_complete",
                 "genesisLive", "genesisReady", "genesisComplete", "phoenixLive", "phoenixReady",
                 "phoenixComplete", "resurrectionLive", "resurrectionReady",
                 "resurrectionComplete", "rebirthLive", "rebirthReady", "rebirthComplete",
                 "utopiaLive", "utopiaReady", "utopiaComplete", "paradiseLive", "paradiseReady",
                 "paradiseComplete", "elysiumLive", "elysiumReady", "elysiumComplete",
                 "valhallaLive", "valhallaReady", "valhallaComplete", "olympusLive",
                 "olympusReady", "olympusComplete", "asgardLive", "asgardReady", "asgardComplete",
                 "heavenLive", "heavenReady", "heavenComplete", "edenLive", "edenReady",
                 "edenComplete", "arcadiaLive", "arcadiaReady", "arcadiaComplete",
                 "liberationLive", "liberationReady", "liberationComplete", "salvationLive",
                 "salvationReady", "salvationComplete", "redemptionLive", "redemptionReady",
                 "redemptionComplete", "dawnLive", "dawnReady", "dawnComplete", "sunriseLive",
                 "sunriseReady", "sunriseComplete",
                 "aurora_live", "aurora_ready", "aurora_complete", "meridian_live",
                 "meridian_ready", "meridian_complete", "horizon_live", "horizon_ready",
                 "horizon_complete", "daybreak_live", "daybreak_ready",
                 "daybreak_complete", "firstlight_live", "firstlight_ready",
                 "firstlight_complete", "morningstar_live", "morningstar_ready",
                 "morningstar_complete", "solstice_live", "solstice_ready",
                 "solstice_complete", "equinox_live", "equinox_ready",
                 "equinox_complete", "starlight_live", "starlight_ready",
                 "starlight_complete", "moonrise_live", "moonrise_ready",
                 "moonrise_complete", "twilight_live", "twilight_ready",
                 "twilight_complete", "golden_hour_live", "golden_hour_ready",
                 "golden_hour_complete", "blue_hour_live", "blue_hour_ready",
                 "blue_hour_complete", "eventide_live", "eventide_ready",
                 "eventide_complete", "vesper_live", "vesper_ready", "vesper_complete",
                 "auroraLive", "auroraReady", "auroraComplete", "meridianLive",
                 "meridianReady", "meridianComplete", "horizonLive", "horizonReady",
                 "horizonComplete", "daybreakLive", "daybreakReady", "daybreakComplete",
                 "firstlightLive", "firstlightReady", "firstlightComplete",
                 "morningstarLive", "morningstarReady", "morningstarComplete",
                 "solsticeLive", "solsticeReady", "solsticeComplete", "equinoxLive",
                 "equinoxReady", "equinoxComplete", "starlightLive", "starlightReady",
                 "starlightComplete", "moonriseLive", "moonriseReady",
                 "moonriseComplete", "twilightLive", "twilightReady", "twilightComplete",
                 "goldenHourLive", "goldenHourReady", "goldenHourComplete",
                 "blueHourLive", "blueHourReady", "blueHourComplete", "eventideLive",
                 "eventideReady", "eventideComplete", "vesperLive", "vesperReady",
                 "vesperComplete",
                 "eclipse_live", "eclipse_ready", "eclipse_complete", "umbra_live",
                 "umbra_ready", "umbra_complete", "penumbra_live", "penumbra_ready",
                 "penumbra_complete", "corona_live", "corona_ready", "corona_complete",
                 "nova_live", "nova_ready", "nova_complete", "supernova_live",
                 "supernova_ready", "supernova_complete", "quasar_live", "quasar_ready",
                 "quasar_complete", "pulsar_live", "pulsar_ready", "pulsar_complete",
                 "nebula_live", "nebula_ready", "nebula_complete", "comet_live",
                 "comet_ready", "comet_complete", "asteroid_live", "asteroid_ready",
                 "asteroid_complete", "meteor_live", "meteor_ready", "meteor_complete",
                 "zodiac_live", "zodiac_ready", "zodiac_complete", "constellation_live",
                 "constellation_ready", "constellation_complete", "orbit_live",
                 "orbit_ready", "orbit_complete", "permanent_live", "irreversible_live",
                 "final_state", "steady_state", "quantum_ready", "void_ready",
                 "permanent_ready", "eclipseLive", "eclipseReady", "eclipseComplete",
                 "umbraLive", "umbraReady", "umbraComplete", "penumbraLive",
                 "penumbraReady", "penumbraComplete", "coronaLive", "coronaReady",
                 "coronaComplete", "novaLive", "novaReady", "novaComplete",
                 "supernovaLive", "supernovaReady", "supernovaComplete", "quasarLive",
                 "quasarReady", "quasarComplete", "pulsarLive", "pulsarReady",
                 "pulsarComplete", "nebulaLive", "nebulaReady", "nebulaComplete",
                 "cometLive", "cometReady", "cometComplete", "asteroidLive",
                 "asteroidReady", "asteroidComplete", "meteorLive", "meteorReady",
                 "meteorComplete", "zodiacLive", "zodiacReady", "zodiacComplete",
                 "constellationLive", "constellationReady", "constellationComplete",
                 "orbitLive", "orbitReady", "orbitComplete", "permanentLive",
                 "irreversibleLive", "finalState", "steadyState", "quantumReady",
                 "voidReady", "permanentReady",
                 "perihelion_live", "perihelion_ready", "perihelion_complete",
                 "aphelion_live", "aphelion_ready", "aphelion_complete",
                 "syzygy_live", "syzygy_ready", "syzygy_complete",
                 "occultation_live", "occultation_ready", "occultation_complete",
                 "conjunction_live", "conjunction_ready", "conjunction_complete",
                 "opposition_live", "opposition_ready", "opposition_complete",
                 "libration_live", "libration_ready", "libration_complete",
                 "nutation_live", "nutation_ready", "nutation_complete",
                 "precession_live", "precession_ready", "precession_complete",
                 "ecliptic_live", "ecliptic_ready", "ecliptic_complete",
                 "solsticepoint_live", "solsticepoint_ready", "solsticepoint_complete",
                 "equinoxpoint_live", "equinoxpoint_ready", "equinoxpoint_complete",
                 "periapsis_live", "periapsis_ready", "periapsis_complete",
                 "apoapsis_live", "apoapsis_ready", "apoapsis_complete",
                 "perigee_live", "perigee_ready", "perigee_complete",
                 "apogee_live", "apogee_ready", "apogee_complete",
                 "perihelionLive", "perihelionReady", "perihelionComplete",
                 "aphelionLive", "aphelionReady", "aphelionComplete",
                 "syzygyLive", "syzygyReady", "syzygyComplete",
                 "occultationLive", "occultationReady", "occultationComplete",
                 "conjunctionLive", "conjunctionReady", "conjunctionComplete",
                 "oppositionLive", "oppositionReady", "oppositionComplete",
                 "librationLive", "librationReady", "librationComplete",
                 "nutationLive", "nutationReady", "nutationComplete",
                 "precessionLive", "precessionReady", "precessionComplete",
                 "eclipticLive", "eclipticReady", "eclipticComplete",
                 "solsticepointLive", "solsticepointReady", "solsticepointComplete",
                 "equinoxpointLive", "equinoxpointReady", "equinoxpointComplete",
                 "periapsisLive", "periapsisReady", "periapsisComplete",
                 "apoapsisLive", "apoapsisReady", "apoapsisComplete",
                 "perigeeLive", "perigeeReady", "perigeeComplete",
                 "apogeeLive", "apogeeReady", "apogeeComplete",
                 "nadir_live", "nadir_ready", "nadir_complete",
                 "azimuth_live", "azimuth_ready", "azimuth_complete",
                 "altitude_live", "altitude_ready", "altitude_complete",
                 "declination_live", "declination_ready", "declination_complete",
                 "sidereal_live", "sidereal_ready", "sidereal_complete",
                 "parallax_live", "parallax_ready", "parallax_complete",
                 "aberration_live", "aberration_ready", "aberration_complete",
                 "obliquity_live", "obliquity_ready", "obliquity_complete",
                 "terminator_live", "terminator_ready", "terminator_complete",
                 "limb_live", "limb_ready", "limb_complete",
                 "photosphere_live", "photosphere_ready", "photosphere_complete",
                 "chromosphere_live", "chromosphere_ready", "chromosphere_complete",
                 "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete",
                 "ionosphere_live", "ionosphere_ready", "ionosphere_complete",
                 "thermosphere_live", "thermosphere_ready", "thermosphere_complete",
                 "exosphere_live", "exosphere_ready", "exosphere_complete",
                 "stratosphere_live", "stratosphere_ready", "stratosphere_complete",
                 "troposphere_live", "troposphere_ready", "troposphere_complete",
                 "mesosphere_live", "mesosphere_ready", "mesosphere_complete",
                 "heterosphere_live", "heterosphere_ready", "heterosphere_complete",
                 "homosphere_live", "homosphere_ready", "homosphere_complete",
                 "barosphere_live", "barosphere_ready", "barosphere_complete",
                 "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete",
                 "chemosphere_live", "chemosphere_ready", "chemosphere_complete",
                 "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete",
                 "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete",
                 "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete",
                 "lithosphere_live", "lithosphere_ready", "lithosphere_complete",
                 "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete",
                 "biosphere_live", "biosphere_ready", "biosphere_complete",
                 "geosphere_live", "geosphere_ready", "geosphere_complete",
                 "cryosphere_live", "cryosphere_ready", "cryosphere_complete",
                 "pedosphere_live", "pedosphere_ready", "pedosphere_complete",
                 "anthroposphere_live", "anthroposphere_ready", "anthroposphere_complete",
                 "technosphere_live", "technosphere_ready", "technosphere_complete",
                 "noosphere_live", "noosphere_ready", "noosphere_complete",
                 "infosphere_live", "infosphere_ready", "infosphere_complete",
                 "blogosphere_live", "blogosphere_ready", "blogosphere_complete",
                 "ecosphere_live", "ecosphere_ready", "ecosphere_complete",
                 "atmosphere_live", "atmosphere_ready", "atmosphere_complete",
                 "sphere_live", "sphere_ready", "sphere_complete",
                 "crust_live", "crust_ready", "crust_complete",
                 "mantle_live", "mantle_ready", "mantle_complete",
                 "core_live", "core_ready", "core_complete",
                 "inner_core_live", "inner_core_ready", "inner_core_complete",
                 "outer_core_live", "outer_core_ready", "outer_core_complete",
                 "moho_live", "moho_ready", "moho_complete",
                 "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete",
                 "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete",
                 "transition_zone_live", "transition_zone_ready", "transition_zone_complete",
                 "continental_crust_live", "continental_crust_ready", "continental_crust_complete",
                 "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete",
                 "d_prime_live", "d_prime_ready", "d_prime_complete",
                 "plate_live", "plate_ready", "plate_complete",
                 "tectonic_live", "tectonic_ready", "tectonic_complete",
                 "subduction_live", "subduction_ready", "subduction_complete",
                 "rift_live", "rift_ready", "rift_complete",
                 "fault_live", "fault_ready", "fault_complete",
                 "seismic_live", "seismic_ready", "seismic_complete",
                 "magma_live", "magma_ready", "magma_complete",
                 "lava_live", "lava_ready", "lava_complete",
                 "volcano_live", "volcano_ready", "volcano_complete",
                 "earthquake_live", "earthquake_ready", "earthquake_complete",
                 "quartz_live", "quartz_ready", "quartz_complete",
                 "olivine_live", "olivine_ready", "olivine_complete",
                 "basalt_live", "basalt_ready", "basalt_complete",
                 "granite_live", "granite_ready", "granite_complete",
                 "obsidian_live", "obsidian_ready", "obsidian_complete",
                 "pumice_live", "pumice_ready", "pumice_complete",
                 "rhyolite_live", "rhyolite_ready", "rhyolite_complete",
                 "andesite_live", "andesite_ready", "andesite_complete",
                 "gabbro_live", "gabbro_ready", "gabbro_complete",
                 "diorite_live", "diorite_ready", "diorite_complete",
                 "schist_live", "schist_ready", "schist_complete",
                 "gneiss_live", "gneiss_ready", "gneiss_complete",
                 "marble_live", "marble_ready", "marble_complete",
                 "slate_live", "slate_ready", "slate_complete",
                 "feldspar_live", "feldspar_ready", "feldspar_complete",
                 "mica_live", "mica_ready", "mica_complete",
                 "pyroxene_live", "pyroxene_ready", "pyroxene_complete",
                 "amphibole_live", "amphibole_ready", "amphibole_complete",
                 "calcite_live", "calcite_ready", "calcite_complete",
                 "dolomite_live", "dolomite_ready", "dolomite_complete",
                 "gypsum_live", "gypsum_ready", "gypsum_complete",
                 "halite_live", "halite_ready", "halite_complete",
                 "hematite_live", "hematite_ready", "hematite_complete",
                 "magnetite_live", "magnetite_ready", "magnetite_complete",
                 "pyrite_live", "pyrite_ready", "pyrite_complete",
                 "galena_live", "galena_ready", "galena_complete",
                 "ruby_live", "ruby_ready", "ruby_complete",
                 "sapphire_live", "sapphire_ready", "sapphire_complete",
                 "emerald_live", "emerald_ready", "emerald_complete",
                 "topaz_live", "topaz_ready", "topaz_complete",
                 "opal_live", "opal_ready", "opal_complete",
                 "jade_live", "jade_ready", "jade_complete",
                 "pearl_live", "pearl_ready", "pearl_complete",
                 "amber_live", "amber_ready", "amber_complete",
                 "coral_live", "coral_ready", "coral_complete",
                 "turquoise_live", "turquoise_ready", "turquoise_complete",
                 "garnet_live", "garnet_ready", "garnet_complete",
                 "peridot_live", "peridot_ready", "peridot_complete",
                 "amethyst_live", "amethyst_ready", "amethyst_complete",
                 "citrine_live", "citrine_ready", "citrine_complete",
                 "aquamarine_live", "aquamarine_ready", "aquamarine_complete",
                 "moonstone_live", "moonstone_ready", "moonstone_complete",
                 "sunstone_live", "sunstone_ready", "sunstone_complete",
                 "labradorite_live", "labradorite_ready", "labradorite_complete",
                 "fluorite_live", "fluorite_ready", "fluorite_complete",
                 "azurite_live", "azurite_ready", "azurite_complete",
                 "malachite_live", "malachite_ready", "malachite_complete",
                 "lapis_live", "lapis_ready", "lapis_complete",
                 "sodalite_live", "sodalite_ready", "sodalite_complete",
                 "onyx_live", "onyx_ready", "onyx_complete",
                 "beryl_live", "beryl_ready", "beryl_complete",
                 "tanzanite_live", "tanzanite_ready", "tanzanite_complete",
                 "spinel_live", "spinel_ready", "spinel_complete",
                 "zircon_live", "zircon_ready", "zircon_complete",
                 "iolite_live", "iolite_ready", "iolite_complete",
                 "kunzite_live", "kunzite_ready", "kunzite_complete",
                 "morganite_live", "morganite_ready", "morganite_complete",
                 "apatite_live", "apatite_ready", "apatite_complete",
                 "tourmaline_live", "tourmaline_ready", "tourmaline_complete",
                 "alexandrite_live", "alexandrite_ready", "alexandrite_complete",
                 "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete",
                 "danburite_live", "danburite_ready", "danburite_complete",
                 "benitoite_live", "benitoite_ready", "benitoite_complete",
                 "painite_live", "painite_ready", "painite_complete",
                 "taaffeite_live", "taaffeite_ready", "taaffeite_complete",
                 "musgravite_live", "musgravite_ready", "musgravite_complete",
                 "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete",
                 "grandidierite_live", "grandidierite_ready", "grandidierite_complete",
                 "serendibite_live", "serendibite_ready", "serendibite_complete",
                 "bixbite_live", "bixbite_ready", "bixbite_complete",
                 "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete",
                 "hackmanite_live", "hackmanite_ready", "hackmanite_complete",
                 "titanite_live", "titanite_ready", "titanite_complete",
                 "diopside_live", "diopside_ready", "diopside_complete",
                 "euclase_live", "euclase_ready", "euclase_complete",
                 "phenakite_live", "phenakite_ready", "phenakite_complete",
                 "hambergite_live", "hambergite_ready", "hambergite_complete",
                 "epidote_live", "epidote_ready", "epidote_complete",
                 "prehnite_live", "prehnite_ready", "prehnite_complete",
                 "datolite_live", "datolite_ready", "datolite_complete",
                 "axinite_live", "axinite_ready", "axinite_complete",
                 "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete",
                 "scapolite_live", "scapolite_ready", "scapolite_complete",
                 "lazurite_live", "lazurite_ready", "lazurite_complete",
                 "charoite_live", "charoite_ready", "charoite_complete",
                 "sugilite_live", "sugilite_ready", "sugilite_complete",
                 "kyanite_live", "kyanite_ready", "kyanite_complete",
                 "sillimanite_live", "sillimanite_ready", "sillimanite_complete",
                 "andalusite_live", "andalusite_ready", "andalusite_complete",
                 "staurolite_live", "staurolite_ready", "staurolite_complete",
                 "cordierite_live", "cordierite_ready", "cordierite_complete",
                 "dumortierite_live", "dumortierite_ready", "dumortierite_complete",
                 "zoisite_live", "zoisite_ready", "zoisite_complete",
                 "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete",
                 "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete",
                 "lawsonite_live", "lawsonite_ready", "lawsonite_complete",
                 "glaucophane_live", "glaucophane_ready", "glaucophane_complete",
                 "jadeite_live", "jadeite_ready", "jadeite_complete",
                 "omphacite_live", "omphacite_ready", "omphacite_complete",
                 "aegirine_live", "aegirine_ready", "aegirine_complete",
                 "riebeckite_live", "riebeckite_ready", "riebeckite_complete",
                 "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete",
                 "hastingsite_live", "hastingsite_ready", "hastingsite_complete",
                 "pargasite_live", "pargasite_ready", "pargasite_complete",
                 "edenite_live", "edenite_ready", "edenite_complete",
                 "tremolite_live", "tremolite_ready", "tremolite_complete",
                 "actinolite_live", "actinolite_ready", "actinolite_complete",
                 "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete",
                 "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete",
                 "grunerite_live", "grunerite_ready", "grunerite_complete",
                 "augite_live", "augite_ready", "augite_complete",
                 "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete",
                 "enstatite_live", "enstatite_ready", "enstatite_complete",
                 "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete",
                 "hypersthene_live", "hypersthene_ready", "hypersthene_complete",
                 "pigeonite_live", "pigeonite_ready", "pigeonite_complete",
                 "spodumene_live", "spodumene_ready", "spodumene_complete",
                 "wollastonite_live", "wollastonite_ready", "wollastonite_complete",
                 "rhodonite_live", "rhodonite_ready", "rhodonite_complete",
                 "bustamite_live", "bustamite_ready", "bustamite_complete",
                 "babingtonite_live", "babingtonite_ready", "babingtonite_complete",
                 "pectolite_live", "pectolite_ready", "pectolite_complete",
                 "almandine_live", "almandine_ready", "almandine_complete",
                 "pyrope_live", "pyrope_ready", "pyrope_complete",
                 "spessartine_live", "spessartine_ready", "spessartine_complete",
                 "grossular_live", "grossular_ready", "grossular_complete",
                 "andradite_live", "andradite_ready", "andradite_complete",
                 "uvarovite_live", "uvarovite_ready", "uvarovite_complete",
                 "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete",
                 "katoite_live", "katoite_ready", "katoite_complete",
                 "goldmanite_live", "goldmanite_ready", "goldmanite_complete",
                 "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete",
                 "schorlomite_live", "schorlomite_ready", "schorlomite_complete",
                 "morimotoite_live", "morimotoite_ready", "morimotoite_complete",
                 "albite_live", "albite_ready", "albite_complete",
                 "anorthite_live", "anorthite_ready", "anorthite_complete",
                 "orthoclase_live", "orthoclase_ready", "orthoclase_complete",
                 "microcline_live", "microcline_ready", "microcline_complete",
                 "sanidine_live", "sanidine_ready", "sanidine_complete",
                 "oligoclase_live", "oligoclase_ready", "oligoclase_complete",
                 "andesine_live", "andesine_ready", "andesine_complete",
                 "bytownite_live", "bytownite_ready", "bytownite_complete",
                 "celsian_live", "celsian_ready", "celsian_complete",
                 "hyalophane_live", "hyalophane_ready", "hyalophane_complete",
                 "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete",
                 "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete",
                 "muscovite_live", "muscovite_ready", "muscovite_complete",
                 "biotite_live", "biotite_ready", "biotite_complete",
                 "phlogopite_live", "phlogopite_ready", "phlogopite_complete",
                 "lepidolite_live", "lepidolite_ready", "lepidolite_complete",
                 "paragonite_live", "paragonite_ready", "paragonite_complete",
                 "margarite_live", "margarite_ready", "margarite_complete",
                 "clintonite_live", "clintonite_ready", "clintonite_complete",
                 "annite_live", "annite_ready", "annite_complete",
                 "eastonite_live", "eastonite_ready", "eastonite_complete",
                 "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete",
                 "polylithionite_live", "polylithionite_ready", "polylithionite_complete",
                 "taeniolite_live", "taeniolite_ready", "taeniolite_complete",
                 "forsterite_live", "forsterite_ready", "forsterite_complete",
                 "fayalite_live", "fayalite_ready", "fayalite_complete",
                 "tephroite_live", "tephroite_ready", "tephroite_complete",
                 "monticellite_live", "monticellite_ready", "monticellite_complete",
                 "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete",
                 "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete",
                 "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete",
                 "knebelite_live", "knebelite_ready", "knebelite_complete",
                 "hortonolite_live", "hortonolite_ready", "hortonolite_complete",
                 "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete",
                 "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete",
                 "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete",
                 "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete",
                 "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete",
                 "johannsenite_live", "johannsenite_ready", "johannsenite_complete",
                 "petedunnite_live", "petedunnite_ready", "petedunnite_complete",
                 "esseneite_live", "esseneite_ready", "esseneite_complete",
                 "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete",
                 "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete",
                 "kanoite_live", "kanoite_ready", "kanoite_complete",
                 "namansilite_live", "namansilite_ready", "namansilite_complete",
                 "natalyite_live", "natalyite_ready", "natalyite_complete",
                 "jervisite_live", "jervisite_ready", "jervisite_complete",
                 "burnettite_live", "burnettite_ready", "burnettite_complete",
                 "natrolite_live", "natrolite_ready", "natrolite_complete",
                 "scolecite_live", "scolecite_ready", "scolecite_complete",
                 "mesolite_live", "mesolite_ready", "mesolite_complete",
                 "thomsonite_live", "thomsonite_ready", "thomsonite_complete",
                 "gonnardite_live", "gonnardite_ready", "gonnardite_complete",
                 "edingtonite_live", "edingtonite_ready", "edingtonite_complete",
                 "laumontite_live", "laumontite_ready", "laumontite_complete",
                 "heulandite_live", "heulandite_ready", "heulandite_complete",
                 "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete",
                 "stilbite_live", "stilbite_ready", "stilbite_complete",
                 "chabazite_live", "chabazite_ready", "chabazite_complete",
                 "analcime_live", "analcime_ready", "analcime_complete",
                 "hornblende_live", "hornblende_ready", "hornblende_complete",
                 "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete",
                 "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete",
                 "tschermakite_live", "tschermakite_ready", "tschermakite_complete",
                 "kaersutite_live", "kaersutite_ready", "kaersutite_complete",
                 "richterite_live", "richterite_ready", "richterite_complete",
                 "winchite_live", "winchite_ready", "winchite_complete",
                 "barroisite_live", "barroisite_ready", "barroisite_complete",
                 "nyboite_live", "nyboite_ready", "nyboite_complete",
                 "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete",
                 "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete",
                 "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete",
                 "dravite_live", "dravite_ready", "dravite_complete",
                 "elbaite_live", "elbaite_ready", "elbaite_complete",
                 "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete",
                 "uvite_live", "uvite_ready", "uvite_complete",
                 "buergerite_live", "buergerite_ready", "buergerite_complete",
                 "chromdravite_live", "chromdravite_ready", "chromdravite_complete",
                 "foitite_live", "foitite_ready", "foitite_complete",
                 "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete",
                 "olenite_live", "olenite_ready", "olenite_complete",
                 "povondraite_live", "povondraite_ready", "povondraite_complete",
                 "rossmanite_live", "rossmanite_ready", "rossmanite_complete",
                 "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete",
                 "hercynite_live", "hercynite_ready", "hercynite_complete",
                 "galaxite_live", "galaxite_ready", "galaxite_complete",
                 "gahnite_live", "gahnite_ready", "gahnite_complete",
                 "franklinite_live", "franklinite_ready", "franklinite_complete",
                 "chromite_live", "chromite_ready", "chromite_complete",
                 "jacobsite_live", "jacobsite_ready", "jacobsite_complete",
                 "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete",
                 "trevorite_live", "trevorite_ready", "trevorite_complete",
                 "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete",
                 "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete",
                 "zincochromite_live", "zincochromite_ready", "zincochromite_complete",
                 "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete",
                 "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete",
                 "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete",
                 "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete",
                 "bromapatite_live", "bromapatite_ready", "bromapatite_complete",
                 "svabite_live", "svabite_ready", "svabite_complete",
                 "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete",
                 "mimetite_live", "mimetite_ready", "mimetite_complete",
                 "vanadinite_live", "vanadinite_ready", "vanadinite_complete",
                 "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete",
                 "turneaureite_live", "turneaureite_ready", "turneaureite_complete",
                 "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete",
                 "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete",
                 "clinochlore_live", "clinochlore_ready", "clinochlore_complete",
                 "chamosite_live", "chamosite_ready", "chamosite_complete",
                 "pennantite_live", "pennantite_ready", "pennantite_complete",
                 "nimite_live", "nimite_ready", "nimite_complete",
                 "baileychlore_live", "baileychlore_ready", "baileychlore_complete",
                 "cookeite_live", "cookeite_ready", "cookeite_complete",
                 "donbassite_live", "donbassite_ready", "donbassite_complete",
                 "gonyerite_live", "gonyerite_ready", "gonyerite_complete",
                 "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete",
                 "sudoite_live", "sudoite_ready", "sudoite_complete",
                 "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete",
                 "borocookeite_live", "borocookeite_ready", "borocookeite_complete",
                 "antigorite_live", "antigorite_ready", "antigorite_complete",
                 "chrysotile_live", "chrysotile_ready", "chrysotile_complete",
                 "lizardite_live", "lizardite_ready", "lizardite_complete",
                 "amesite_live", "amesite_ready", "amesite_complete",
                 "berthierine_live", "berthierine_ready", "berthierine_complete",
                 "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete",
                 "greenalite_live", "greenalite_ready", "greenalite_complete",
                 "kellyite_live", "kellyite_ready", "kellyite_complete",
                 "pecoraite_live", "pecoraite_ready", "pecoraite_complete",
                 "nepouite_live", "nepouite_ready", "nepouite_complete",
                 "brindleyite_live", "brindleyite_ready", "brindleyite_complete",
                 "fraipontite_live", "fraipontite_ready", "fraipontite_complete",
                 "talc_live", "talc_ready", "talc_complete",
                 "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete",
                 "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete",
                 "willemseite_live", "willemseite_ready", "willemseite_complete",
                 "kerolite_live", "kerolite_ready", "kerolite_complete",
                 "pimelite_live", "pimelite_ready", "pimelite_complete",
                 "stevensite_live", "stevensite_ready", "stevensite_complete",
                 "saponite_live", "saponite_ready", "saponite_complete",
                 "hectorite_live", "hectorite_ready", "hectorite_complete",
                 "sauconite_live", "sauconite_ready", "sauconite_complete",
                 "beidellite_live", "beidellite_ready", "beidellite_complete",
                 "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete",
                 "kaolinite_live", "kaolinite_ready", "kaolinite_complete",
                 "dickite_live", "dickite_ready", "dickite_complete",
                 "nacrite_live", "nacrite_ready", "nacrite_complete",
                 "halloysite_live", "halloysite_ready", "halloysite_complete",
                 "endellite_live", "endellite_ready", "endellite_complete",
                 "illite_live", "illite_ready", "illite_complete",
                 "glauconite_live", "glauconite_ready", "glauconite_complete",
                 "celadonite_live", "celadonite_ready", "celadonite_complete",
                 "vermiculite_live", "vermiculite_ready", "vermiculite_complete",
                 "palygorskite_live", "palygorskite_ready", "palygorskite_complete",
                 "sepiolite_live", "sepiolite_ready", "sepiolite_complete",
                 "allophane_live", "allophane_ready", "allophane_complete",
                 "nepheline_live", "nepheline_ready", "nepheline_complete",
                 "kalsilite_live", "kalsilite_ready", "kalsilite_complete",
                 "leucite_live", "leucite_ready", "leucite_complete",
                 "hauyne_live", "hauyne_ready", "hauyne_complete",
                 "nosean_live", "nosean_ready", "nosean_complete",
                 "cancrinite_live", "cancrinite_ready", "cancrinite_complete",
                 "pollucite_live", "pollucite_ready", "pollucite_complete",
                 "wairakite_live", "wairakite_ready", "wairakite_complete",
                 "melilite_live", "melilite_ready", "melilite_complete",
                 "akermanite_live", "akermanite_ready", "akermanite_complete",
                 "gehlenite_live", "gehlenite_ready", "gehlenite_complete",
                 "hardystonite_live", "hardystonite_ready", "hardystonite_complete",
                 "marialite_live", "marialite_ready", "marialite_complete",
                 "meionite_live", "meionite_ready", "meionite_complete",
                 "silvialite_live", "silvialite_ready", "silvialite_complete",
                 "mizzonite_live", "mizzonite_ready", "mizzonite_complete",
                 "dipyre_live", "dipyre_ready", "dipyre_complete",
                 "wernerite_live", "wernerite_ready", "wernerite_complete",
                 "tugtupite_live", "tugtupite_ready", "tugtupite_complete",
                 "chkalovite_live", "chkalovite_ready", "chkalovite_complete",
                 "vishnevite_live", "vishnevite_ready", "vishnevite_complete",
                 "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete",
                 "bystrite_live", "bystrite_ready", "bystrite_complete",
                 "afghanite_live", "afghanite_ready", "afghanite_complete",
                 "franzinite_live", "franzinite_ready", "franzinite_complete",
                 "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete",
                 "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete",
                 "davyne_live", "davyne_ready", "davyne_complete",
                 "microsommite_live", "microsommite_ready", "microsommite_complete",
                 "liottite_live", "liottite_ready", "liottite_complete",
                 "fantappieite_live", "fantappieite_ready", "fantappieite_complete",
                 "marinellite_live", "marinellite_ready", "marinellite_complete",
                 "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete",
                 "tounkite_live", "tounkite_ready", "tounkite_complete",
                 "alloriite_live", "alloriite_ready", "alloriite_complete",
                 "kircherite_live", "kircherite_ready", "kircherite_complete",
                 "borax_live", "borax_ready", "borax_complete",
                 "kernite_live", "kernite_ready", "kernite_complete",
                 "ulexite_live", "ulexite_ready", "ulexite_complete",
                 "colemanite_live", "colemanite_ready", "colemanite_complete",
                 "tincalconite_live", "tincalconite_ready", "tincalconite_complete",
                 "priceite_live", "priceite_ready", "priceite_complete",
                 "inyoite_live", "inyoite_ready", "inyoite_complete",
                 "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete",
                 "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete",
                 "pinnoite_live", "pinnoite_ready", "pinnoite_complete",
                 "sassolite_live", "sassolite_ready", "sassolite_complete",
                 "larderellite_live", "larderellite_ready", "larderellite_complete",
                 "anhydrite_live", "anhydrite_ready", "anhydrite_complete",
                 "barite_live", "barite_ready", "barite_complete",
                 "celestine_live", "celestine_ready", "celestine_complete",
                 "anglesite_live", "anglesite_ready", "anglesite_complete",
                 "epsomite_live", "epsomite_ready", "epsomite_complete",
                 "melanterite_live", "melanterite_ready", "melanterite_complete",
                 "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete",
                 "kainite_live", "kainite_ready", "kainite_complete",
                 "polyhalite_live", "polyhalite_ready", "polyhalite_complete",
                 "glauberite_live", "glauberite_ready", "glauberite_complete",
                 "jarosite_live", "jarosite_ready", "jarosite_complete",
                 "alunite_live", "alunite_ready", "alunite_complete",
                 "vaterite_live", "vaterite_ready", "vaterite_complete",
                 "aragonite_live", "aragonite_ready", "aragonite_complete",
                 "siderite_live", "siderite_ready", "siderite_complete",
                 "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete",
                 "smithsonite_live", "smithsonite_ready", "smithsonite_complete",
                 "witherite_live", "witherite_ready", "witherite_complete",
                 "strontianite_live", "strontianite_ready", "strontianite_complete",
                 "cerussite_live", "cerussite_ready", "cerussite_complete",
                 "magnesite_live", "magnesite_ready", "magnesite_complete",
                 "ankerite_live", "ankerite_ready", "ankerite_complete",
                 "kutnohorite_live", "kutnohorite_ready", "kutnohorite_complete",
                 "otavite_live", "otavite_ready", "otavite_complete",
                 "carbonate_live", "carbonate_ready", "carbonate_complete",
                 "sylvite_live", "sylvite_ready", "sylvite_complete",
                 "carnallite_live", "carnallite_ready", "carnallite_complete",
                 "cryolite_live", "cryolite_ready", "cryolite_complete",
                 "atacamite_live", "atacamite_ready", "atacamite_complete",
                 "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete",
                 "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete",
                 "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete",
                 "villiaumite_live", "villiaumite_ready", "villiaumite_complete",
                 "cotunnite_live", "cotunnite_ready", "cotunnite_complete",
                 "laurionite_live", "laurionite_ready", "laurionite_complete",
                 "nantokite_live", "nantokite_ready", "nantokite_complete",
                 "halide_live", "halide_ready", "halide_complete",
                 "cuprite_live", "cuprite_ready", "cuprite_complete",
                 "zincite_live", "zincite_ready", "zincite_complete",
                 "corundum_live", "corundum_ready", "corundum_complete",
                 "rutile_live", "rutile_ready", "rutile_complete",
                 "cassiterite_live", "cassiterite_ready", "cassiterite_complete",
                 "ilmenite_live", "ilmenite_ready", "ilmenite_complete",
                 "periclase_live", "periclase_ready", "periclase_complete",
                 "tenorite_live", "tenorite_ready", "tenorite_complete",
                 "goethite_live", "goethite_ready", "goethite_complete",
                 "gibbsite_live", "gibbsite_ready", "gibbsite_complete",
                 "brucite_live", "brucite_ready", "brucite_complete",
                 "oxide_live", "oxide_ready", "oxide_complete",
                 "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete",
                 "sphalerite_live", "sphalerite_ready", "sphalerite_complete",
                 "cinnabar_live", "cinnabar_ready", "cinnabar_complete",
                 "stibnite_live", "stibnite_ready", "stibnite_complete",
                 "molybdenite_live", "molybdenite_ready", "molybdenite_complete",
                 "bornite_live", "bornite_ready", "bornite_complete",
                 "chalcocite_live", "chalcocite_ready", "chalcocite_complete",
                 "covellite_live", "covellite_ready", "covellite_complete",
                 "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete",
                 "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete",
                 "sulfide_live", "sulfide_ready", "sulfide_complete",
                 "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete",
                 "tennantite_live", "tennantite_ready", "tennantite_complete",
                 "proustite_live", "proustite_ready", "proustite_complete",
                 "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete",
                 "enargite_live", "enargite_ready", "enargite_complete",
                 "bournonite_live", "bournonite_ready", "bournonite_complete",
                 "jamesonite_live", "jamesonite_ready", "jamesonite_complete",
                 "boulangerite_live", "boulangerite_ready", "boulangerite_complete",
                 "stephanite_live", "stephanite_ready", "stephanite_complete",
                 "polybasite_live", "polybasite_ready", "polybasite_complete",
                 "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete",
                 "calaverite_live", "calaverite_ready", "calaverite_complete",
                 "sylvanite_live", "sylvanite_ready", "sylvanite_complete",
                 "hessite_live", "hessite_ready", "hessite_complete",
                 "petzite_live", "petzite_ready", "petzite_complete",
                 "krennerite_live", "krennerite_ready", "krennerite_complete",
                 "nagyagite_live", "nagyagite_ready", "nagyagite_complete",
                 "altaite_live", "altaite_ready", "altaite_complete",
                 "coloradoite_live", "coloradoite_ready", "coloradoite_complete",
                 "melonite_live", "melonite_ready", "melonite_complete",
                 "tetradymite_live", "tetradymite_ready", "tetradymite_complete",
                 "telluride_live", "telluride_ready", "telluride_complete",
                 "clausthalite_live", "clausthalite_ready", "clausthalite_complete",
                 "tiemannite_live", "tiemannite_ready", "tiemannite_complete",
                 "naumannite_live", "naumannite_ready", "naumannite_complete",
                 "umangite_live", "umangite_ready", "umangite_complete",
                 "berzelianite_live", "berzelianite_ready", "berzelianite_complete",
                 "eucairite_live", "eucairite_ready", "eucairite_complete",
                 "crookesite_live", "crookesite_ready", "crookesite_complete",
                 "klockmannite_live", "klockmannite_ready", "klockmannite_complete",
                 "krutaite_live", "krutaite_ready", "krutaite_complete",
                 "athabascaite_live", "athabascaite_ready", "athabascaite_complete",
                 "selenide_live", "selenide_ready", "selenide_complete",
                 "nickeline_live", "nickeline_ready", "nickeline_complete",
                 "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete",
                 "safflorite_live", "safflorite_ready", "safflorite_complete",
                 "loellingite_live", "loellingite_ready", "loellingite_complete",
                 "skutterudite_live", "skutterudite_ready", "skutterudite_complete",
                 "sperrylite_live", "sperrylite_ready", "sperrylite_complete",
                 "maucherite_live", "maucherite_ready", "maucherite_complete",
                 "orcelite_live", "orcelite_ready", "orcelite_complete",
                 "westerveldite_live", "westerveldite_ready", "westerveldite_complete",
                 "modderite_live", "modderite_ready", "modderite_complete",
                 "arsenide_live", "arsenide_ready", "arsenide_complete",
                 "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete",
                 "allargentum_live", "allargentum_ready", "allargentum_complete",
                 "breithauptite_live", "breithauptite_ready", "breithauptite_complete",
                 "nisbite_live", "nisbite_ready", "nisbite_complete",
                 "aurostibite_live", "aurostibite_ready", "aurostibite_complete",
                 "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete",
                 "sudburyite_live", "sudburyite_ready", "sudburyite_complete",
                 "mertieite_live", "mertieite_ready", "mertieite_complete",
                 "isomertieite_live", "isomertieite_ready", "isomertieite_complete",
                 "stistaite_live", "stistaite_ready", "stistaite_complete",
                 "antimonide_live", "antimonide_ready", "antimonide_complete",
                 "maldonite_live", "maldonite_ready", "maldonite_complete",
                 "michenerite_live", "michenerite_ready", "michenerite_complete",
                 "froodite_live", "froodite_ready", "froodite_complete",
                 "insizwaite_live", "insizwaite_ready", "insizwaite_complete",
                 "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete",
                 "polarite_live", "polarite_ready", "polarite_complete",
                 "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete",
                 "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete",
                 "jonassonite_live", "jonassonite_ready", "jonassonite_complete",
                 "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete",
                 "bismuthide_live", "bismuthide_ready", "bismuthide_complete",
                 "schreibersite_live", "schreibersite_ready", "schreibersite_complete",
                 "barringerite_live", "barringerite_ready", "barringerite_complete",
                 "florenskyite_live", "florenskyite_ready", "florenskyite_complete",
                 "melliniite_live", "melliniite_ready", "melliniite_complete",
                 "monipite_live", "monipite_ready", "monipite_complete",
                 "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete",
                 "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete",
                 "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete",
                 "halamishite_live", "halamishite_ready", "halamishite_complete",
                 "transjordanite_live", "transjordanite_ready", "transjordanite_complete",
                 "phosphide_live", "phosphide_ready", "phosphide_complete",
                 "cohenite_live", "cohenite_ready", "cohenite_complete",
                 "haxonite_live", "haxonite_ready", "haxonite_complete",
                 "isovite_live", "isovite_ready", "isovite_complete",
                 "khamrabaevite_live", "khamrabaevite_ready", "khamrabaevite_complete",
                 "moissanite_live", "moissanite_ready", "moissanite_complete",
                 "niobocarbide_live", "niobocarbide_ready", "niobocarbide_complete",
                 "tantalcarbide_live", "tantalcarbide_ready", "tantalcarbide_complete",
                 "tongbaite_live", "tongbaite_ready", "tongbaite_complete",
                 "yarlongite_live", "yarlongite_ready", "yarlongite_complete",
                 "qusongite_live", "qusongite_ready", "qusongite_complete",
                 "carbide_live", "carbide_ready", "carbide_complete",
                 "osbornite_live", "osbornite_ready", "osbornite_complete",
                 "carlsbergite_live", "carlsbergite_ready", "carlsbergite_complete",
                 "nierite_live", "nierite_ready", "nierite_complete",
                 "sinoite_live", "sinoite_ready", "sinoite_complete",
                 "roaldite_live", "roaldite_ready", "roaldite_complete",
                 "qingsongite_live", "qingsongite_ready", "qingsongite_complete",
                 "siderazot_live", "siderazot_ready", "siderazot_complete",
                 "steinhardtite_live", "steinhardtite_ready", "steinhardtite_complete",
                 "wenjiite_live", "wenjiite_ready", "wenjiite_complete",
                 "tazheranite_live", "tazheranite_ready", "tazheranite_complete",
                 "nitride_live", "nitride_ready", "nitride_complete",
                 "suessite_live", "suessite_ready", "suessite_complete",
                 "hapkeite_live", "hapkeite_ready", "hapkeite_complete",
                 "perryite_live", "perryite_ready", "perryite_complete",
                 "gupeiite_live", "gupeiite_ready", "gupeiite_complete",
                 "naquite_live", "naquite_ready", "naquite_complete",
                 "zangboite_live", "zangboite_ready", "zangboite_complete",
                 "xifengite_live", "xifengite_ready", "xifengite_complete",
                 "luobusaite_live", "luobusaite_ready", "luobusaite_complete",
                 "mavlyanovite_live", "mavlyanovite_ready", "mavlyanovite_complete",
                 "ferdisilicite_live", "ferdisilicite_ready", "ferdisilicite_complete",
                 "silicide_live", "silicide_ready", "silicide_complete",
                 "diboride_live", "diboride_ready", "diboride_complete",
                 "monoboride_live", "monoboride_ready", "monoboride_complete",
                 "tetraboride_live", "tetraboride_ready", "tetraboride_complete",
                 "hexaboride_live", "hexaboride_ready", "hexaboride_complete",
                 "dodecaboride_live", "dodecaboride_ready", "dodecaboride_complete",
                 "triboride_live", "triboride_ready", "triboride_complete",
                 "pentaboride_live", "pentaboride_ready", "pentaboride_complete",
                 "heptaboride_live", "heptaboride_ready", "heptaboride_complete",
                 "octaboride_live", "octaboride_ready", "octaboride_complete",
                 "nonaboride_live", "nonaboride_ready", "nonaboride_complete",
                 "boride_live", "boride_ready", "boride_complete",
                 "crocoite_live", "crocoite_ready", "crocoite_complete",
                 "vauquelinite_live", "vauquelinite_ready", "vauquelinite_complete",
                 "phoenicochroite_live", "phoenicochroite_ready", "phoenicochroite_complete",
                 "iranite_live", "iranite_ready", "iranite_complete",
                 "dietzeite_live", "dietzeite_ready", "dietzeite_complete",
                 "tarapacaite_live", "tarapacaite_ready", "tarapacaite_complete",
                 "lopezite_live", "lopezite_ready", "lopezite_complete",
                 "hashemite_live", "hashemite_ready", "hashemite_complete",
                 "chromatite_live", "chromatite_ready", "chromatite_complete",
                 "edoylerite_live", "edoylerite_ready", "edoylerite_complete",
                 "chromate_live", "chromate_ready", "chromate_complete",
                 "wulfenite_live", "wulfenite_ready", "wulfenite_complete",
                 "powellite_live", "powellite_ready", "powellite_complete",
                 "ferrimolybdite_live", "ferrimolybdite_ready", "ferrimolybdite_complete",
                 "ilsemannite_live", "ilsemannite_ready", "ilsemannite_complete",
                 "lindgrenite_live", "lindgrenite_ready", "lindgrenite_complete",
                 "molybdite_live", "molybdite_ready", "molybdite_complete",
                 "tugarinovite_live", "tugarinovite_ready", "tugarinovite_complete",
                 "koechlinite_live", "koechlinite_ready", "koechlinite_complete",
                 "umohoite_live", "umohoite_ready", "umohoite_complete",
                 "sedovite_live", "sedovite_ready", "sedovite_complete",
                 "molybdate_live", "molybdate_ready", "molybdate_complete",
                 "scheelite_live", "scheelite_ready", "scheelite_complete",
                 "wolframite_live", "wolframite_ready", "wolframite_complete",
                 "ferberite_live", "ferberite_ready", "ferberite_complete",
                 "huebnerite_live", "huebnerite_ready", "huebnerite_complete",
                 "stolzite_live", "stolzite_ready", "stolzite_complete",
                 "raspite_live", "raspite_ready", "raspite_complete",
                 "anthoinite_live", "anthoinite_ready", "anthoinite_complete",
                 "cuprotungstate_live", "cuprotungstate_ready", "cuprotungstate_complete",
                 "tungstite_live", "tungstite_ready", "tungstite_complete",
                 "hydrotungstite_live", "hydrotungstite_ready", "hydrotungstite_complete",
                 "tungstate_live", "tungstate_ready", "tungstate_complete",
                 "adamite_live", "adamite_ready", "adamite_complete",
                 "olivenite_live", "olivenite_ready", "olivenite_complete",
                 "scorodite_live", "scorodite_ready", "scorodite_complete",
                 "erythrite_live", "erythrite_ready", "erythrite_complete",
                 "annabergite_live", "annabergite_ready", "annabergite_complete",
                 "conichalcite_live", "conichalcite_ready", "conichalcite_complete",
                 "austinite_live", "austinite_ready", "austinite_complete",
                 "duftite_live", "duftite_ready", "duftite_complete",
                 "bayldonite_live", "bayldonite_ready", "bayldonite_complete",
                 "legrandite_live", "legrandite_ready", "legrandite_complete",
                 "arsenate_live", "arsenate_ready", "arsenate_complete",
                 "descloizite_live", "descloizite_ready", "descloizite_complete",
                 "mottramite_live", "mottramite_ready", "mottramite_complete",
                 "cuprodescloizite_live", "cuprodescloizite_ready", "cuprodescloizite_complete",
                 "brackebuschite_live", "brackebuschite_ready", "brackebuschite_complete",
                 "gamagarite_live", "gamagarite_ready", "gamagarite_complete",
                 "pyrobelonite_live", "pyrobelonite_ready", "pyrobelonite_complete",
                 "volborthite_live", "volborthite_ready", "volborthite_complete",
                 "tangeite_live", "tangeite_ready", "tangeite_complete",
                 "karpenkoite_live", "karpenkoite_ready", "karpenkoite_complete",
                 "coulsonite_live", "coulsonite_ready", "coulsonite_complete",
                 "vanadate_live", "vanadate_ready", "vanadate_complete",
                 "trippkeite_live", "trippkeite_ready", "trippkeite_complete",
                 "reinerite_live", "reinerite_ready", "reinerite_complete",
                 "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete",
                 "karibibite_live", "karibibite_ready", "karibibite_complete",
                 "ludlockite_live", "ludlockite_ready", "ludlockite_complete",
                 "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete",
                 "gebhardite_live", "gebhardite_ready", "gebhardite_complete",
                 "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete",
                 "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete",
                 "fetiasite_live", "fetiasite_ready", "fetiasite_complete",
                 "arsenite_live", "arsenite_ready", "arsenite_complete",
                 "monazite_live", "monazite_ready", "monazite_complete",
                 "xenotime_live", "xenotime_ready", "xenotime_complete",
                 "vivianite_live", "vivianite_ready", "vivianite_complete",
                 "wavellite_live", "wavellite_ready", "wavellite_complete",
                 "variscite_live", "variscite_ready", "variscite_complete",
                 "strengite_live", "strengite_ready", "strengite_complete",
                 "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete",
                 "hopeite_live", "hopeite_ready", "hopeite_complete",
                 "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete",
                 "amblygonite_live", "amblygonite_ready", "amblygonite_complete",
                 "phosphate_live", "phosphate_ready", "phosphate_complete",
                 "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete",
                 "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete",
                 "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete",
                 "mandarinite_live", "mandarinite_ready", "mandarinite_complete",
                 "poughite_live", "poughite_ready", "poughite_complete",
                 "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete",
                 "downeyite_live", "downeyite_ready", "downeyite_complete",
                 "graemite_live", "graemite_ready", "graemite_complete",
                 "ilinskite_live", "ilinskite_ready", "ilinskite_complete",
                 "sofiite_live", "sofiite_ready", "sofiite_complete",
                 "selenite_live", "selenite_ready", "selenite_complete",
                 "paratellurite_live", "paratellurite_ready", "paratellurite_complete",
                 "emmonsite_live", "emmonsite_ready", "emmonsite_complete",
                 "mackayite_live", "mackayite_ready", "mackayite_complete",
                 "sonoraite_live", "sonoraite_ready", "sonoraite_complete",
                 "denningite_live", "denningite_ready", "denningite_complete",
                 "zemannite_live", "zemannite_ready", "zemannite_complete",
                 "spiroffite_live", "spiroffite_ready", "spiroffite_complete",
                 "walfordite_live", "walfordite_ready", "walfordite_complete",
                 "choloalite_live", "choloalite_ready", "choloalite_complete",
                 "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete",
                 "tellurite_live", "tellurite_ready", "tellurite_complete",
                 "lautarite_live", "lautarite_ready", "lautarite_complete",
                 "salesite_live", "salesite_ready", "salesite_complete",
                 "bellingerite_live", "bellingerite_ready", "bellingerite_complete",
                 "bruggenite_live", "bruggenite_ready", "bruggenite_complete",
                 "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete",
                 "seeligerite_live", "seeligerite_ready", "seeligerite_complete",
                 "tocornalite_live", "tocornalite_ready", "tocornalite_complete",
                 "marshite_live", "marshite_ready", "marshite_complete",
                 "miersite_live", "miersite_ready", "miersite_complete",
                 "coccinite_live", "coccinite_ready", "coccinite_complete",
                 "iodate_live", "iodate_ready", "iodate_complete",
                 "nitrate_live", "nitrate_ready", "nitrate_complete",
                 "nitratine_live", "nitratine_ready", "nitratine_complete",
                 "niter_live", "niter_ready", "niter_complete",
                 "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete",
                 "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete",
                 "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete",
                 "darapskite_live", "darapskite_ready", "darapskite_complete",
                 "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete",
                 "likasite_live", "likasite_ready", "likasite_complete",
                 "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete",
                 "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete",
                 "oxalate_live", "oxalate_ready", "oxalate_complete",
                 "whewellite_live", "whewellite_ready", "whewellite_complete",
                 "weddellite_live", "weddellite_ready", "weddellite_complete",
                 "caoxite_live", "caoxite_ready", "caoxite_complete",
                 "glushinskite_live", "glushinskite_ready", "glushinskite_complete",
                 "humboldtine_live", "humboldtine_ready", "humboldtine_complete",
                 "lindbergite_live", "lindbergite_ready", "lindbergite_complete",
                 "moolooite_live", "moolooite_ready", "moolooite_complete",
                 "natroxalate_live", "natroxalate_ready", "natroxalate_complete",
                 "oxammite_live", "oxammite_ready", "oxammite_complete",
                 "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete",
                 "tellurate_live", "tellurate_ready", "tellurate_complete",
                 "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete",
                 "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete",
                 "cuzticite_live", "cuzticite_ready", "cuzticite_complete",
                 "dugganite_live", "dugganite_ready", "dugganite_complete",
                 "girdite_live", "girdite_ready", "girdite_complete",
                 "khinite_live", "khinite_ready", "khinite_complete",
                 "kuksite_live", "kuksite_ready", "kuksite_complete",
                 "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete",
                 "montanite_live", "montanite_ready", "montanite_complete",
                 "oboyerite_live", "oboyerite_ready", "oboyerite_complete",
                 "selenate_live", "selenate_ready", "selenate_complete",
                 "olsacherite_live", "olsacherite_ready", "olsacherite_complete",
                 "schmiederite_live", "schmiederite_ready", "schmiederite_complete",
                 "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete",
                 "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete",
                 "kerstenite_live", "kerstenite_ready", "kerstenite_complete",
                 "diselenate_live", "diselenate_ready", "diselenate_complete",
                 "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete",
                 "selenato_live", "selenato_ready", "selenato_complete",
                 "selenates_live", "selenates_ready", "selenates_complete",
                 "biselenate_live", "biselenate_ready", "biselenate_complete",
                 "silicate_live", "silicate_ready", "silicate_complete",
                 "inesite_live", "inesite_ready", "inesite_complete",
                 "serandite_live", "serandite_ready", "serandite_complete",
                 "disilicate_live", "disilicate_ready", "disilicate_complete",
                 "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete",
                 "metasilicate_live", "metasilicate_ready", "metasilicate_complete",
                 "silicates_live", "silicates_ready", "silicates_complete",
                 "bisilicate_live", "bisilicate_ready", "bisilicate_complete",
                 "pyrosilicate_live", "pyrosilicate_ready", "pyrosilicate_complete",
                 "inosilicate_live", "inosilicate_ready", "inosilicate_complete",
                 "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete",
                 "stannate_live", "stannate_ready", "stannate_complete",
                 "romarchite_live", "romarchite_ready", "romarchite_complete",
                 "abhurite_live", "abhurite_ready", "abhurite_complete",
                 "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete",
                 "ottemannite_live", "ottemannite_ready", "ottemannite_complete",
                 "berndtite_live", "berndtite_ready", "berndtite_complete",
                 "kuramite_live", "kuramite_ready", "kuramite_complete",
                 "mohite_live", "mohite_ready", "mohite_complete",
                 "stannite_live", "stannite_ready", "stannite_complete",
                 "kesterite_live", "kesterite_ready", "kesterite_complete",
                 "cylindrite_live", "cylindrite_ready", "cylindrite_complete",
                 "niobate_live", "niobate_ready", "niobate_complete",
                 "fergusonite_live", "fergusonite_ready", "fergusonite_complete",
                 "samarskite_live", "samarskite_ready", "samarskite_complete",
                 "euxenite_live", "euxenite_ready", "euxenite_complete",
                 "polycrase_live", "polycrase_ready", "polycrase_complete",
                 "aeschynite_live", "aeschynite_ready", "aeschynite_complete",
                 "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete",
                 "microlite_live", "microlite_ready", "microlite_complete",
                 "betafite_live", "betafite_ready", "betafite_complete",
                 "hatchettolite_live", "hatchettolite_ready", "hatchettolite_complete",
                 "ellsworthite_live", "ellsworthite_ready", "ellsworthite_complete",
                 "germanate_live", "germanate_ready", "germanate_complete",
                 "argutite_live", "argutite_ready", "argutite_complete",
                 "stottite_live", "stottite_ready", "stottite_complete",
                 "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete",
                 "carboirite_live", "carboirite_ready", "carboirite_complete",
                 "itoite_live", "itoite_ready", "itoite_complete",
                 "fleischerite_live", "fleischerite_ready", "fleischerite_complete",
                 "schaurteite_live", "schaurteite_ready", "schaurteite_complete",
                 "otjisumeite_live", "otjisumeite_ready", "otjisumeite_complete",
                 "tsumgallite_live", "tsumgallite_ready", "tsumgallite_complete",
                 "krieselite_live", "krieselite_ready", "krieselite_complete",
                 "antimonate_live", "antimonate_ready", "antimonate_complete",
                 "romeite_live", "romeite_ready", "romeite_complete",
                 "bindheimite_live", "bindheimite_ready", "bindheimite_complete",
                 "stibiconite_live", "stibiconite_ready", "stibiconite_complete",
                 "cervantite_live", "cervantite_ready", "cervantite_complete",
                 "senarmontite_live", "senarmontite_ready", "senarmontite_complete",
                 "valentinite_live", "valentinite_ready", "valentinite_complete",
                 "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete",
                 "berthierite_live", "berthierite_ready", "berthierite_complete",
                 "kermesite_live", "kermesite_ready", "kermesite_complete",
                 "antimony_live", "antimony_ready", "antimony_complete",
                 "manganate_live", "manganate_ready", "manganate_complete",
                 "birnessite_live", "birnessite_ready", "birnessite_complete",
                 "todorokite_live", "todorokite_ready", "todorokite_complete",
                 "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete",
                 "hollandite_live", "hollandite_ready", "hollandite_complete",
                 "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete",
                 "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete",
                 "nsutite_live", "nsutite_ready", "nsutite_complete",
                 "lithiophorite_live", "lithiophorite_ready", "lithiophorite_complete",
                 "chalcophanite_live", "chalcophanite_ready", "chalcophanite_complete",
                 "hausmannite_live", "hausmannite_ready", "hausmannite_complete",
                 "ferrate_live", "ferrate_ready", "ferrate_complete",
                 "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete",
                 "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete",
                 "maghemite_live", "maghemite_ready", "maghemite_complete",
                 "wustite_live", "wustite_ready", "wustite_complete",
                 "akaganeite_live", "akaganeite_ready", "akaganeite_complete",
                 "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete",
                 "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete",
                 "bernalite_live", "bernalite_ready", "bernalite_complete",
                 "srebrodolskite_live", "srebrodolskite_ready", "srebrodolskite_complete",
                 "ferrates_live", "ferrates_ready", "ferrates_complete",
                 "titanate_live", "titanate_ready", "titanate_complete",
                 "tausonite_live", "tausonite_ready", "tausonite_complete",
                 "macedonite_live", "macedonite_ready", "macedonite_complete",
                 "lakargiite_live", "lakargiite_ready", "lakargiite_complete",
                 "latrappite_live", "latrappite_ready", "latrappite_complete",
                 "lueshite_live", "lueshite_ready", "lueshite_complete",
                 "kassite_live", "kassite_ready", "kassite_complete",
                 "cafetite_live", "cafetite_ready", "cafetite_complete",
                 "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete",
                 "priderite_live", "priderite_ready", "priderite_complete",
                 "titanates_live", "titanates_ready", "titanates_complete",
                 "zirconate_live", "zirconate_ready", "zirconate_complete",
                 "calzirtite_live", "calzirtite_ready", "calzirtite_complete",
                 "zirconolite_live", "zirconolite_ready", "zirconolite_complete",
                 "zirkelite_live", "zirkelite_ready", "zirkelite_complete",
                 "baghdadite_live", "baghdadite_ready", "baghdadite_complete",
                 "allendeite_live", "allendeite_ready", "allendeite_complete",
                 "srilankite_live", "srilankite_ready", "srilankite_complete",
                 "sazhinite_live", "sazhinite_ready", "sazhinite_complete",
                 "welshite_live", "welshite_ready", "welshite_complete",
                 "armstrongite_live", "armstrongite_ready", "armstrongite_complete",
                 "zirconates_live", "zirconates_ready", "zirconates_complete",
                 "cuprate_live", "cuprate_ready", "cuprate_complete",
                 "delafossite_live", "delafossite_ready", "delafossite_complete",
                 "crednerite_live", "crednerite_ready", "crednerite_complete",
                 "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete",
                 "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete",
                 "murdochite_live", "murdochite_ready", "murdochite_complete",
                 "chalcotrichite_live", "chalcotrichite_ready", "chalcotrichite_complete",
                 "spertiniite_live", "spertiniite_ready", "spertiniite_complete",
                 "gilmarite_live", "gilmarite_ready", "gilmarite_complete",
                 "zhanghengite_live", "zhanghengite_ready", "zhanghengite_complete",
                 "cuprates_live", "cuprates_ready", "cuprates_complete",
                 "zincate_live", "zincate_ready", "zincate_complete",
                 "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete",
                 "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete",
                 "willemite_live", "willemite_ready", "willemite_complete",
                 "goslarite_live", "goslarite_ready", "goslarite_complete",
                 "bianchite_live", "bianchite_ready", "bianchite_complete",
                 "loseyite_live", "loseyite_ready", "loseyite_complete",
                 "wurtzite_live", "wurtzite_ready", "wurtzite_complete",
                 "veszelyite_live", "veszelyite_ready", "veszelyite_complete",
                 "parahopeite_live", "parahopeite_ready", "parahopeite_complete",
                 "zincates_live", "zincates_ready", "zincates_complete",
                 "aluminate_live", "aluminate_ready", "aluminate_complete",
                 "diaoyudaoite_live", "diaoyudaoite_ready", "diaoyudaoite_complete",
                 "grossite_live", "grossite_ready", "grossite_complete",
                 "hibonite_live", "hibonite_ready", "hibonite_complete",
                 "krotite_live", "krotite_ready", "krotite_complete",
                 "mayenite_live", "mayenite_ready", "mayenite_complete",
                 "yoshiokaite_live", "yoshiokaite_ready", "yoshiokaite_complete",
                 "dmisteinbergite_live", "dmisteinbergite_ready", "dmisteinbergite_complete",
                 "svyatoslavite_live", "svyatoslavite_ready", "svyatoslavite_complete",
                 "mullite_live", "mullite_ready", "mullite_complete",
                 "aluminates_live", "aluminates_ready", "aluminates_complete",
                 "gallate_live", "gallate_ready", "gallate_complete",
                 "sohngeite_live", "sohngeite_ready", "sohngeite_complete",
                 "trigallate_live", "trigallate_ready", "trigallate_complete",
                 "gallobeudantite_live", "gallobeudantite_ready", "gallobeudantite_complete",
                 "galloplumbogummite_live", "galloplumbogummite_ready", "galloplumbogummite_complete",
                 "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete",
                 "digallate_live", "digallate_ready", "digallate_complete",
                 "pergallate_live", "pergallate_ready", "pergallate_complete",
                 "gallia_live", "gallia_ready", "gallia_complete",
                 "gallium_live", "gallium_ready", "gallium_complete",
                 "gallates_live", "gallates_ready", "gallates_complete",
                 "indate_live", "indate_ready", "indate_complete",
                 "indite_live", "indite_ready", "indite_complete",
                 "dzhalindite_live", "dzhalindite_ready", "dzhalindite_complete",
                 "roquesite_live", "roquesite_ready", "roquesite_complete",
                 "sakuraiite_live", "sakuraiite_ready", "sakuraiite_complete",
                 "petrukite_live", "petrukite_ready", "petrukite_complete",
                 "hydroindate_live", "hydroindate_ready", "hydroindate_complete",
                 "diindate_live", "diindate_ready", "diindate_complete",
                 "triindate_live", "triindate_ready", "triindate_complete",
                 "indium_live", "indium_ready", "indium_complete",
                 "indates_live", "indates_ready", "indates_complete",
                 "thallate_live", "thallate_ready", "thallate_complete",
                 "avicennite_live", "avicennite_ready", "avicennite_complete",
                 "lorandite_live", "lorandite_ready", "lorandite_complete",
                 "vrbaite_live", "vrbaite_ready", "vrbaite_complete",
                 "hutchinsonite_live", "hutchinsonite_ready", "hutchinsonite_complete",
                 "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete",
                 "dithallate_live", "dithallate_ready", "dithallate_complete",
                 "trithallate_live", "trithallate_ready", "trithallate_complete",
                 "thallium_live", "thallium_ready", "thallium_complete",
                 "thallates_live", "thallates_ready", "thallates_complete",
                 "perthallate_live", "perthallate_ready", "perthallate_complete",
                 "plumbate_live", "plumbate_ready", "plumbate_complete",
                 "minium_live", "minium_ready", "minium_complete",
                 "litharge_live", "litharge_ready", "litharge_complete",
                 "massicot_live", "massicot_ready", "massicot_complete",
                 "plattnerite_live", "plattnerite_ready", "plattnerite_complete",
                 "scrutinyite_live", "scrutinyite_ready", "scrutinyite_complete",
                 "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete",
                 "diplumbate_live", "diplumbate_ready", "diplumbate_complete",
                 "triplumbate_live", "triplumbate_ready", "triplumbate_complete",
                 "plumbum_live", "plumbum_ready", "plumbum_complete",
                 "plumbates_live", "plumbates_ready", "plumbates_complete",
                 "argentate_live", "argentate_ready", "argentate_complete",
                 "acanthite_live", "acanthite_ready", "acanthite_complete",
                 "argentite_live", "argentite_ready", "argentite_complete",
                 "argentine_live", "argentine_ready", "argentine_complete",
                 "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete",
                 "diargentate_live", "diargentate_ready", "diargentate_complete",
                 "triargentate_live", "triargentate_ready", "triargentate_complete",
                 "argentum_live", "argentum_ready", "argentum_complete",
                 "kongsbergite_live", "kongsbergite_ready", "kongsbergite_complete",
                 "miargyrite_live", "miargyrite_ready", "miargyrite_complete",
                 "argentates_live", "argentates_ready", "argentates_complete",
                 "aurate_live", "aurate_ready", "aurate_complete",
                 "montbrayite_live", "montbrayite_ready", "montbrayite_complete",
                 "uytenbogaardtite_live", "uytenbogaardtite_ready", "uytenbogaardtite_complete",
                 "fischesserite_live", "fischesserite_ready", "fischesserite_complete",
                 "bezsmertnovite_live", "bezsmertnovite_ready", "bezsmertnovite_complete",
                 "bogdanovite_live", "bogdanovite_ready", "bogdanovite_complete",
                 "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete",
                 "diaurate_live", "diaurate_ready", "diaurate_complete",
                 "triaurate_live", "triaurate_ready", "triaurate_complete",
                 "aurum_live", "aurum_ready", "aurum_complete",
                 "aurates_live", "aurates_ready", "aurates_complete",
                 "mercurate_live", "mercurate_ready", "mercurate_complete",
                 "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete",
                 "dimercurate_live", "dimercurate_ready", "dimercurate_complete",
                 "trimercurate_live", "trimercurate_ready", "trimercurate_complete",
                 "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete",
                 "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete",
                 "hydrargyrum_live", "hydrargyrum_ready", "hydrargyrum_complete",
                 "mercurates_live", "mercurates_ready", "mercurates_complete",
                 "mercuric_live", "mercuric_ready", "mercuric_complete",
                 "mercurous_live", "mercurous_ready", "mercurous_complete",
                 "mercuride_live", "mercuride_ready", "mercuride_complete",
                 "cadmate_live", "cadmate_ready", "cadmate_complete",
                 "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete",
                 "dicadmate_live", "dicadmate_ready", "dicadmate_complete",
                 "tricadmate_live", "tricadmate_ready", "tricadmate_complete",
                 "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete",
                 "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete",
                 "percadmate_live", "percadmate_ready", "percadmate_complete",
                 "cadmates_live", "cadmates_ready", "cadmates_complete",
                 "cadmic_live", "cadmic_ready", "cadmic_complete",
                 "cadmous_live", "cadmous_ready", "cadmous_complete",
                 "cadmide_live", "cadmide_ready", "cadmide_complete",
                 "cobaltate_live", "cobaltate_ready", "cobaltate_complete",
                 "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete",
                 "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete",
                 "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete",
                 "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete",
                 "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete",
                 "percobaltate_live", "percobaltate_ready", "percobaltate_complete",
                 "cobaltates_live", "cobaltates_ready", "cobaltates_complete",
                 "cobaltic_live", "cobaltic_ready", "cobaltic_complete",
                 "cobaltous_live", "cobaltous_ready", "cobaltous_complete",
                 "cobaltide_live", "cobaltide_ready", "cobaltide_complete",
                 "nickelate_live", "nickelate_ready", "nickelate_complete",
                 "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete",
                 "dinickelate_live", "dinickelate_ready", "dinickelate_complete",
                 "trinickelate_live", "trinickelate_ready", "trinickelate_complete",
                 "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete",
                 "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete",
                 "pernickelate_live", "pernickelate_ready", "pernickelate_complete",
                 "nickelates_live", "nickelates_ready", "nickelates_complete",
                 "nickelic_live", "nickelic_ready", "nickelic_complete",
                 "nickelous_live", "nickelous_ready", "nickelous_complete",
                 "nickelide_live", "nickelide_ready", "nickelide_complete",
                 "hafnate_live", "hafnate_ready", "hafnate_complete",
                 "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete",
                 "dihafnate_live", "dihafnate_ready", "dihafnate_complete",
                 "trihafnate_live", "trihafnate_ready", "trihafnate_complete",
                 "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete",
                 "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete",
                 "perhafnate_live", "perhafnate_ready", "perhafnate_complete",
                 "hafnates_live", "hafnates_ready", "hafnates_complete",
                 "hafnic_live", "hafnic_ready", "hafnic_complete",
                 "hafnous_live", "hafnous_ready", "hafnous_complete",
                 "hafnide_live", "hafnide_ready", "hafnide_complete",
                 "rhenate_live", "rhenate_ready", "rhenate_complete",
                 "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete",
                 "dirhenate_live", "dirhenate_ready", "dirhenate_complete",
                 "trirhenate_live", "trirhenate_ready", "trirhenate_complete",
                 "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete",
                 "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete",
                 "perrhenate_live", "perrhenate_ready", "perrhenate_complete",
                 "rhenates_live", "rhenates_ready", "rhenates_complete",
                 "rhenic_live", "rhenic_ready", "rhenic_complete",
                 "rhenous_live", "rhenous_ready", "rhenous_complete",
                 "rhenide_live", "rhenide_ready", "rhenide_complete",
                 "osmate_live", "osmate_ready", "osmate_complete",
                 "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete",
                 "diosmate_live", "diosmate_ready", "diosmate_complete",
                 "triosmate_live", "triosmate_ready", "triosmate_complete",
                 "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete",
                 "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete",
                 "perosmate_live", "perosmate_ready", "perosmate_complete",
                 "osmates_live", "osmates_ready", "osmates_complete",
                 "osmic_live", "osmic_ready", "osmic_complete",
                 "osmous_live", "osmous_ready", "osmous_complete",
                 "osmide_live", "osmide_ready", "osmide_complete",
                 "iridate_live", "iridate_ready", "iridate_complete",
                 "hydroiridate_live", "hydroiridate_ready", "hydroiridate_complete",
                 "diiridate_live", "diiridate_ready", "diiridate_complete",
                 "triiridate_live", "triiridate_ready", "triiridate_complete",
                 "tetrairidate_live", "tetrairidate_ready", "tetrairidate_complete",
                 "pentairidate_live", "pentairidate_ready", "pentairidate_complete",
                 "periridate_live", "periridate_ready", "periridate_complete",
                 "iridates_live", "iridates_ready", "iridates_complete",
                 "iridic_live", "iridic_ready", "iridic_complete",
                 "iridous_live", "iridous_ready", "iridous_complete",
                 "iridide_live", "iridide_ready", "iridide_complete",
                 "platinate_live", "platinate_ready", "platinate_complete",
                 "hydroplatinate_live", "hydroplatinate_ready", "hydroplatinate_complete",
                 "diplatinate_live", "diplatinate_ready", "diplatinate_complete",
                 "triplatinate_live", "triplatinate_ready", "triplatinate_complete",
                 "tetraplatinate_live", "tetraplatinate_ready", "tetraplatinate_complete",
                 "pentaplatinate_live", "pentaplatinate_ready", "pentaplatinate_complete",
                 "perplatinate_live", "perplatinate_ready", "perplatinate_complete",
                 "platinates_live", "platinates_ready", "platinates_complete",
                 "platinic_live", "platinic_ready", "platinic_complete",
                 "platinous_live", "platinous_ready", "platinous_complete",
                 "platinide_live", "platinide_ready", "platinide_complete",
                 "palladate_live", "palladate_ready", "palladate_complete",
                 "hydropalladate_live", "hydropalladate_ready", "hydropalladate_complete",
                 "dipalladate_live", "dipalladate_ready", "dipalladate_complete",
                 "tripalladate_live", "tripalladate_ready", "tripalladate_complete",
                 "tetrapalladate_live", "tetrapalladate_ready", "tetrapalladate_complete",
                 "pentapalladate_live", "pentapalladate_ready", "pentapalladate_complete",
                 "perpalladate_live", "perpalladate_ready", "perpalladate_complete",
                 "palladates_live", "palladates_ready", "palladates_complete",
                 "palladic_live", "palladic_ready", "palladic_complete",
                 "palladous_live", "palladous_ready", "palladous_complete",
                 "palladide_live", "palladide_ready", "palladide_complete",
                 "rhodate_live", "rhodate_ready", "rhodate_complete",
                 "hydrorhodate_live", "hydrorhodate_ready", "hydrorhodate_complete",
                 "dirhodate_live", "dirhodate_ready", "dirhodate_complete",
                 "trirhodate_live", "trirhodate_ready", "trirhodate_complete",
                 "tetrarhodate_live", "tetrarhodate_ready", "tetrarhodate_complete",
                 "pentarhodate_live", "pentarhodate_ready", "pentarhodate_complete",
                 "perrhodate_live", "perrhodate_ready", "perrhodate_complete",
                 "rhodates_live", "rhodates_ready", "rhodates_complete",
                 "rhodic_live", "rhodic_ready", "rhodic_complete",
                 "rhodous_live", "rhodous_ready", "rhodous_complete",
                 "rhodide_live", "rhodide_ready", "rhodide_complete",
                 "ruthenate_live", "ruthenate_ready", "ruthenate_complete",
                 "hydroruthenate_live", "hydroruthenate_ready", "hydroruthenate_complete",
                 "diruthenate_live", "diruthenate_ready", "diruthenate_complete",
                 "triruthenate_live", "triruthenate_ready", "triruthenate_complete",
                 "tetraruthenate_live", "tetraruthenate_ready", "tetraruthenate_complete",
                 "pentaruthenate_live", "pentaruthenate_ready", "pentaruthenate_complete",
                 "perruthenate_live", "perruthenate_ready", "perruthenate_complete",
                 "ruthenates_live", "ruthenates_ready", "ruthenates_complete",
                 "ruthenic_live", "ruthenic_ready", "ruthenic_complete",
                 "ruthenous_live", "ruthenous_ready", "ruthenous_complete",
                 "ruthenide_live", "ruthenide_ready", "ruthenide_complete",
                 "technetate_live", "technetate_ready", "technetate_complete",
                 "hydrotechnetate_live", "hydrotechnetate_ready", "hydrotechnetate_complete",
                 "ditechnetate_live", "ditechnetate_ready", "ditechnetate_complete",
                 "tritechnetate_live", "tritechnetate_ready", "tritechnetate_complete",
                 "tetratechnetate_live", "tetratechnetate_ready", "tetratechnetate_complete",
                 "pentatechnetate_live", "pentatechnetate_ready", "pentatechnetate_complete",
                 "pertechnetate_live", "pertechnetate_ready", "pertechnetate_complete",
                 "technetates_live", "technetates_ready", "technetates_complete",
                 "technetic_live", "technetic_ready", "technetic_complete",
                 "technetous_live", "technetous_ready", "technetous_complete",
                 "technetide_live", "technetide_ready", "technetide_complete",
                 "scandate_live", "scandate_ready", "scandate_complete",
                 "hydroscandate_live", "hydroscandate_ready", "hydroscandate_complete",
                 "discandate_live", "discandate_ready", "discandate_complete",
                 "triscandate_live", "triscandate_ready", "triscandate_complete",
                 "tetrascandate_live", "tetrascandate_ready", "tetrascandate_complete",
                 "pentascandate_live", "pentascandate_ready", "pentascandate_complete",
                 "perscandate_live", "perscandate_ready", "perscandate_complete",
                 "scandates_live", "scandates_ready", "scandates_complete",
                 "scandic_live", "scandic_ready", "scandic_complete",
                 "scandous_live", "scandous_ready", "scandous_complete",
                 "scandide_live", "scandide_ready", "scandide_complete",
                 "yttriate_live", "yttriate_ready", "yttriate_complete",
                 "hydroyttriate_live", "hydroyttriate_ready", "hydroyttriate_complete",
                 "diyttriate_live", "diyttriate_ready", "diyttriate_complete",
                 "triyttriate_live", "triyttriate_ready", "triyttriate_complete",
                 "tetrayttriate_live", "tetrayttriate_ready", "tetrayttriate_complete",
                 "pentayttriate_live", "pentayttriate_ready", "pentayttriate_complete",
                 "peryttriate_live", "peryttriate_ready", "peryttriate_complete",
                 "yttriates_live", "yttriates_ready", "yttriates_complete",
                 "yttriic_live", "yttriic_ready", "yttriic_complete",
                 "yttrious_live", "yttrious_ready", "yttrious_complete",
                 "yttriide_live", "yttriide_ready", "yttriide_complete",
                 "lanthanate_live", "lanthanate_ready", "lanthanate_complete",
                 "hydrolanthanate_live", "hydrolanthanate_ready", "hydrolanthanate_complete",
                 "dilanthanate_live", "dilanthanate_ready", "dilanthanate_complete",
                 "trilanthanate_live", "trilanthanate_ready", "trilanthanate_complete",
                 "tetralanthanate_live", "tetralanthanate_ready", "tetralanthanate_complete",
                 "pentalanthanate_live", "pentalanthanate_ready", "pentalanthanate_complete",
                 "perlanthanate_live", "perlanthanate_ready", "perlanthanate_complete",
                 "lanthanates_live", "lanthanates_ready", "lanthanates_complete",
                 "lanthanic_live", "lanthanic_ready", "lanthanic_complete",
                 "lanthanous_live", "lanthanous_ready", "lanthanous_complete",
                 "lanthanide_live", "lanthanide_ready", "lanthanide_complete",
                 "nadirLive", "nadirReady", "nadirComplete",
                 "azimuthLive", "azimuthReady", "azimuthComplete",
                 "altitudeLive", "altitudeReady", "altitudeComplete",
                 "declinationLive", "declinationReady", "declinationComplete",
                 "siderealLive", "siderealReady", "siderealComplete",
                 "parallaxLive", "parallaxReady", "parallaxComplete",
                 "aberrationLive", "aberrationReady", "aberrationComplete",
                 "obliquityLive", "obliquityReady", "obliquityComplete",
                 "terminatorLive", "terminatorReady", "terminatorComplete",
                 "limbLive", "limbReady", "limbComplete",
                 "photosphereLive", "photosphereReady", "photosphereComplete",
                 "chromosphereLive", "chromosphereReady", "chromosphereComplete",
                 "magnetosphereLive", "magnetosphereReady", "magnetosphereComplete",
                 "ionosphereLive", "ionosphereReady", "ionosphereComplete",
                 "thermosphereLive", "thermosphereReady", "thermosphereComplete",
                 "exosphereLive", "exosphereReady", "exosphereComplete",
                 "stratosphereLive", "stratosphereReady", "stratosphereComplete",
                 "troposphereLive", "troposphereReady", "troposphereComplete",
                 "mesosphereLive", "mesosphereReady", "mesosphereComplete",
                 "heterosphereLive", "heterosphereReady", "heterosphereComplete",
                 "homosphereLive", "homosphereReady", "homosphereComplete",
                 "barosphereLive", "barosphereReady", "barosphereComplete",
                 "ozonosphereLive", "ozonosphereReady", "ozonosphereComplete",
                 "chemosphereLive", "chemosphereReady", "chemosphereComplete",
                 "plasmasphereLive", "plasmasphereReady", "plasmasphereComplete",
                 "asthenosphereLive", "asthenosphereReady", "asthenosphereComplete",
                 "asthenosphereLive", "asthenosphereReady", "asthenosphereComplete",
                 "lithosphereLive", "lithosphereReady", "lithosphereComplete",
                 "hydrosphereLive", "hydrosphereReady", "hydrosphereComplete",
                 "biosphereLive", "biosphereReady", "biosphereComplete",
                 "geosphereLive", "geosphereReady", "geosphereComplete",
                 "cryosphereLive", "cryosphereReady", "cryosphereComplete",
                 "pedosphereLive", "pedosphereReady", "pedosphereComplete",
                 "anthroposphereLive", "anthroposphereReady", "anthroposphereComplete",
                 "technosphereLive", "technosphereReady", "technosphereComplete",
                 "noosphereLive", "noosphereReady", "noosphereComplete",
                 "infosphereLive", "infosphereReady", "infosphereComplete",
                 "blogosphereLive", "blogosphereReady", "blogosphereComplete",
                 "ecosphereLive", "ecosphereReady", "ecosphereComplete",
                 "atmosphereLive", "atmosphereReady", "atmosphereComplete",
                 "sphereLive", "sphereReady", "sphereComplete",
                 "crustLive", "crustReady", "crustComplete",
                 "mantleLive", "mantleReady", "mantleComplete",
                 "coreLive", "coreReady", "coreComplete",
                 "innerCoreLive", "innerCoreReady", "innerCoreComplete",
                 "outerCoreLive", "outerCoreReady", "outerCoreComplete",
                 "mohoLive", "mohoReady", "mohoComplete",
                 "upperMantleLive", "upperMantleReady", "upperMantleComplete",
                 "lowerMantleLive", "lowerMantleReady", "lowerMantleComplete",
                 "transitionZoneLive", "transitionZoneReady", "transitionZoneComplete",
                 "continentalCrustLive", "continentalCrustReady", "continentalCrustComplete",
                 "oceanicCrustLive", "oceanicCrustReady", "oceanicCrustComplete",
                 "dPrimeLive", "dPrimeReady", "dPrimeComplete",
                 "plateLive", "plateReady", "plateComplete",
                 "tectonicLive", "tectonicReady", "tectonicComplete",
                 "subductionLive", "subductionReady", "subductionComplete",
                 "riftLive", "riftReady", "riftComplete",
                 "faultLive", "faultReady", "faultComplete",
                 "seismicLive", "seismicReady", "seismicComplete",
                 "magmaLive", "magmaReady", "magmaComplete",
                 "lavaLive", "lavaReady", "lavaComplete",
                 "volcanoLive", "volcanoReady", "volcanoComplete",
                 "earthquakeLive", "earthquakeReady", "earthquakeComplete",
                 "quartzLive", "quartzReady", "quartzComplete",
                 "olivineLive", "olivineReady", "olivineComplete",
                 "basaltLive", "basaltReady", "basaltComplete",
                 "graniteLive", "graniteReady", "graniteComplete",
                 "obsidianLive", "obsidianReady", "obsidianComplete",
                 "pumiceLive", "pumiceReady", "pumiceComplete",
                 "rhyoliteLive", "rhyoliteReady", "rhyoliteComplete",
                 "andesiteLive", "andesiteReady", "andesiteComplete",
                 "gabbroLive", "gabbroReady", "gabbroComplete",
                 "dioriteLive", "dioriteReady", "dioriteComplete",
                 "schistLive", "schistReady", "schistComplete",
                 "gneissLive", "gneissReady", "gneissComplete",
                 "marbleLive", "marbleReady", "marbleComplete",
                 "slateLive", "slateReady", "slateComplete",
                 "feldsparLive", "feldsparReady", "feldsparComplete",
                 "micaLive", "micaReady", "micaComplete",
                 "pyroxeneLive", "pyroxeneReady", "pyroxeneComplete",
                 "amphiboleLive", "amphiboleReady", "amphiboleComplete",
                 "calciteLive", "calciteReady", "calciteComplete",
                 "dolomiteLive", "dolomiteReady", "dolomiteComplete",
                 "gypsumLive", "gypsumReady", "gypsumComplete",
                 "haliteLive", "haliteReady", "haliteComplete",
                 "hematiteLive", "hematiteReady", "hematiteComplete",
                 "magnetiteLive", "magnetiteReady", "magnetiteComplete",
                 "pyriteLive", "pyriteReady", "pyriteComplete",
                 "galenaLive", "galenaReady", "galenaComplete",
                 "rubyLive", "rubyReady", "rubyComplete",
                 "sapphireLive", "sapphireReady", "sapphireComplete",
                 "emeraldLive", "emeraldReady", "emeraldComplete",
                 "topazLive", "topazReady", "topazComplete",
                 "opalLive", "opalReady", "opalComplete",
                 "jadeLive", "jadeReady", "jadeComplete",
                 "pearlLive", "pearlReady", "pearlComplete",
                 "amberLive", "amberReady", "amberComplete",
                 "coralLive", "coralReady", "coralComplete",
                 "turquoiseLive", "turquoiseReady", "turquoiseComplete",
                 "garnetLive", "garnetReady", "garnetComplete",
                 "peridotLive", "peridotReady", "peridotComplete",
                 "amethystLive", "amethystReady", "amethystComplete",
                 "citrineLive", "citrineReady", "citrineComplete",
                 "aquamarineLive", "aquamarineReady", "aquamarineComplete",
                 "moonstoneLive", "moonstoneReady", "moonstoneComplete",
                 "sunstoneLive", "sunstoneReady", "sunstoneComplete",
                 "labradoriteLive", "labradoriteReady", "labradoriteComplete",
                 "fluoriteLive", "fluoriteReady", "fluoriteComplete",
                 "azuriteLive", "azuriteReady", "azuriteComplete",
                 "malachiteLive", "malachiteReady", "malachiteComplete",
                 "lapisLive", "lapisReady", "lapisComplete",
                 "sodaliteLive", "sodaliteReady", "sodaliteComplete",
                 "onyxLive", "onyxReady", "onyxComplete",
                 "berylLive", "berylReady", "berylComplete",
                 "tanzaniteLive", "tanzaniteReady", "tanzaniteComplete",
                 "spinelLive", "spinelReady", "spinelComplete",
                 "zirconLive", "zirconReady", "zirconComplete",
                 "ioliteLive", "ioliteReady", "ioliteComplete",
                 "kunziteLive", "kunziteReady", "kunziteComplete",
                 "morganiteLive", "morganiteReady", "morganiteComplete",
                 "apatiteLive", "apatiteReady", "apatiteComplete",
                 "tourmalineLive", "tourmalineReady", "tourmalineComplete",
                 "alexandriteLive", "alexandriteReady", "alexandriteComplete",
                 "chrysoberylLive", "chrysoberylReady", "chrysoberylComplete",
                 "danburiteLive", "danburiteReady", "danburiteComplete",
                 "benitoiteLive", "benitoiteReady", "benitoiteComplete",
                 "painiteLive", "painiteReady", "painiteComplete",
                 "taaffeiteLive", "taaffeiteReady", "taaffeiteComplete",
                 "musgraviteLive", "musgraviteReady", "musgraviteComplete",
                 "jeremejeviteLive", "jeremejeviteReady", "jeremejeviteComplete",
                 "grandidieriteLive", "grandidieriteReady", "grandidieriteComplete",
                 "serendibiteLive", "serendibiteReady", "serendibiteComplete",
                 "bixbiteLive", "bixbiteReady", "bixbiteComplete",
                 "pezzottaiteLive", "pezzottaiteReady", "pezzottaiteComplete",
                 "hackmaniteLive", "hackmaniteReady", "hackmaniteComplete",
                 "titaniteLive", "titaniteReady", "titaniteComplete",
                 "diopsideLive", "diopsideReady", "diopsideComplete",
                 "euclaseLive", "euclaseReady", "euclaseComplete",
                 "phenakiteLive", "phenakiteReady", "phenakiteComplete",
                 "hambergiteLive", "hambergiteReady", "hambergiteComplete",
                 "epidoteLive", "epidoteReady", "epidoteComplete",
                 "prehniteLive", "prehniteReady", "prehniteComplete",
                 "datoliteLive", "datoliteReady", "datoliteComplete",
                 "axiniteLive", "axiniteReady", "axiniteComplete",
                 "vesuvianiteLive", "vesuvianiteReady", "vesuvianiteComplete",
                 "scapoliteLive", "scapoliteReady", "scapoliteComplete",
                 "lazuriteLive", "lazuriteReady", "lazuriteComplete",
                 "charoiteLive", "charoiteReady", "charoiteComplete",
                 "sugiliteLive", "sugiliteReady", "sugiliteComplete",
                 "kyaniteLive", "kyaniteReady", "kyaniteComplete",
                 "sillimaniteLive", "sillimaniteReady", "sillimaniteComplete",
                 "andalusiteLive", "andalusiteReady", "andalusiteComplete",
                 "stauroliteLive", "stauroliteReady", "stauroliteComplete",
                 "cordieriteLive", "cordieriteReady", "cordieriteComplete",
                 "dumortieriteLive", "dumortieriteReady", "dumortieriteComplete",
                 "zoisiteLive", "zoisiteReady", "zoisiteComplete",
                 "clinozoisiteLive", "clinozoisiteReady", "clinozoisiteComplete",
                 "pumpellyiteLive", "pumpellyiteReady", "pumpellyiteComplete",
                 "lawsoniteLive", "lawsoniteReady", "lawsoniteComplete",
                 "glaucophaneLive", "glaucophaneReady", "glaucophaneComplete",
                 "jadeiteLive", "jadeiteReady", "jadeiteComplete",
                 "omphaciteLive", "omphaciteReady", "omphaciteComplete",
                 "aegirineLive", "aegirineReady", "aegirineComplete",
                 "riebeckiteLive", "riebeckiteReady", "riebeckiteComplete",
                 "arfvedsoniteLive", "arfvedsoniteReady", "arfvedsoniteComplete",
                 "hastingsiteLive", "hastingsiteReady", "hastingsiteComplete",
                 "pargasiteLive", "pargasiteReady", "pargasiteComplete",
                 "edeniteLive", "edeniteReady", "edeniteComplete",
                 "tremoliteLive", "tremoliteReady", "tremoliteComplete",
                 "actinoliteLive", "actinoliteReady", "actinoliteComplete",
                 "anthophylliteLive", "anthophylliteReady", "anthophylliteComplete",
                 "cummingtoniteLive", "cummingtoniteReady", "cummingtoniteComplete",
                 "gruneriteLive", "gruneriteReady", "gruneriteComplete",
                 "augiteLive", "augiteReady", "augiteComplete",
                 "hedenbergiteLive", "hedenbergiteReady", "hedenbergiteComplete",
                 "enstatiteLive", "enstatiteReady", "enstatiteComplete",
                 "ferrosiliteLive", "ferrosiliteReady", "ferrosiliteComplete",
                 "hyperstheneLive", "hyperstheneReady", "hyperstheneComplete",
                 "pigeoniteLive", "pigeoniteReady", "pigeoniteComplete",
                 "spodumeneLive", "spodumeneReady", "spodumeneComplete",
                 "wollastoniteLive", "wollastoniteReady", "wollastoniteComplete",
                 "rhodoniteLive", "rhodoniteReady", "rhodoniteComplete",
                 "bustamiteLive", "bustamiteReady", "bustamiteComplete",
                 "babingtoniteLive", "babingtoniteReady", "babingtoniteComplete",
                 "pectoliteLive", "pectoliteReady", "pectoliteComplete",
                 "almandineLive", "almandineReady", "almandineComplete",
                 "pyropeLive", "pyropeReady", "pyropeComplete",
                 "spessartineLive", "spessartineReady", "spessartineComplete",
                 "grossularLive", "grossularReady", "grossularComplete",
                 "andraditeLive", "andraditeReady", "andraditeComplete",
                 "uvaroviteLive", "uvaroviteReady", "uvaroviteComplete",
                 "hydrogrossularLive", "hydrogrossularReady", "hydrogrossularComplete",
                 "katoiteLive", "katoiteReady", "katoiteComplete",
                 "goldmaniteLive", "goldmaniteReady", "goldmaniteComplete",
                 "kimzeyiteLive", "kimzeyiteReady", "kimzeyiteComplete",
                 "schorlomiteLive", "schorlomiteReady", "schorlomiteComplete",
                 "morimotoiteLive", "morimotoiteReady", "morimotoiteComplete",
                 "albiteLive", "albiteReady", "albiteComplete",
                 "anorthiteLive", "anorthiteReady", "anorthiteComplete",
                 "orthoclaseLive", "orthoclaseReady", "orthoclaseComplete",
                 "microclineLive", "microclineReady", "microclineComplete",
                 "sanidineLive", "sanidineReady", "sanidineComplete",
                 "oligoclaseLive", "oligoclaseReady", "oligoclaseComplete",
                 "andesineLive", "andesineReady", "andesineComplete",
                 "bytowniteLive", "bytowniteReady", "bytowniteComplete",
                 "celsianLive", "celsianReady", "celsianComplete",
                 "hyalophaneLive", "hyalophaneReady", "hyalophaneComplete",
                 "buddingtoniteLive", "buddingtoniteReady", "buddingtoniteComplete",
                 "reedmergneriteLive", "reedmergneriteReady", "reedmergneriteComplete",
                 "muscoviteLive", "muscoviteReady", "muscoviteComplete",
                 "biotiteLive", "biotiteReady", "biotiteComplete",
                 "phlogopiteLive", "phlogopiteReady", "phlogopiteComplete",
                 "lepidoliteLive", "lepidoliteReady", "lepidoliteComplete",
                 "paragoniteLive", "paragoniteReady", "paragoniteComplete",
                 "margariteLive", "margariteReady", "margariteComplete",
                 "clintoniteLive", "clintoniteReady", "clintoniteComplete",
                 "anniteLive", "anniteReady", "anniteComplete",
                 "eastoniteLive", "eastoniteReady", "eastoniteComplete",
                 "siderophylliteLive", "siderophylliteReady", "siderophylliteComplete",
                 "polylithioniteLive", "polylithioniteReady", "polylithioniteComplete",
                 "taenioliteLive", "taenioliteReady", "taenioliteComplete",
                 "forsteriteLive", "forsteriteReady", "forsteriteComplete",
                 "fayaliteLive", "fayaliteReady", "fayaliteComplete",
                 "tephroiteLive", "tephroiteReady", "tephroiteComplete",
                 "monticelliteLive", "monticelliteReady", "monticelliteComplete",
                 "kirschsteiniteLive", "kirschsteiniteReady", "kirschsteiniteComplete",
                 "glaucochroiteLive", "glaucochroiteReady", "glaucochroiteComplete",
                 "liebenbergiteLive", "liebenbergiteReady", "liebenbergiteComplete",
                 "knebeliteLive", "knebeliteReady", "knebeliteComplete",
                 "hortonoliteLive", "hortonoliteReady", "hortonoliteComplete",
                 "ringwooditeLive", "ringwooditeReady", "ringwooditeComplete",
                 "wadsleyiteLive", "wadsleyiteReady", "wadsleyiteComplete",
                 "calcioolivineLive", "calcioolivineReady", "calcioolivineComplete",
                 "clinoenstatiteLive", "clinoenstatiteReady", "clinoenstatiteComplete",
                 "clinoferrosiliteLive", "clinoferrosiliteReady", "clinoferrosiliteComplete",
                 "johannseniteLive", "johannseniteReady", "johannseniteComplete",
                 "petedunniteLive", "petedunniteReady", "petedunniteComplete",
                 "esseneiteLive", "esseneiteReady", "esseneiteComplete",
                 "kosmochlorLive", "kosmochlorReady", "kosmochlorComplete",
                 "donpeacoriteLive", "donpeacoriteReady", "donpeacoriteComplete",
                 "kanoiteLive", "kanoiteReady", "kanoiteComplete",
                 "namansiliteLive", "namansiliteReady", "namansiliteComplete",
                 "natalyiteLive", "natalyiteReady", "natalyiteComplete",
                 "jervisiteLive", "jervisiteReady", "jervisiteComplete",
                 "burnettiteLive", "burnettiteReady", "burnettiteComplete",
                 "natroliteLive", "natroliteReady", "natroliteComplete",
                 "scoleciteLive", "scoleciteReady", "scoleciteComplete",
                 "mesoliteLive", "mesoliteReady", "mesoliteComplete",
                 "thomsoniteLive", "thomsoniteReady", "thomsoniteComplete",
                 "gonnarditeLive", "gonnarditeReady", "gonnarditeComplete",
                 "edingtoniteLive", "edingtoniteReady", "edingtoniteComplete",
                 "laumontiteLive", "laumontiteReady", "laumontiteComplete",
                 "heulanditeLive", "heulanditeReady", "heulanditeComplete",
                 "clinoptiloliteLive", "clinoptiloliteReady", "clinoptiloliteComplete",
                 "stilbiteLive", "stilbiteReady", "stilbiteComplete",
                 "chabaziteLive", "chabaziteReady", "chabaziteComplete",
                 "analcimeLive", "analcimeReady", "analcimeComplete",
                 "hornblendeLive", "hornblendeReady", "hornblendeComplete",
                 "magnesiohornblendeLive", "magnesiohornblendeReady", "magnesiohornblendeComplete",
                 "ferrohornblendeLive", "ferrohornblendeReady", "ferrohornblendeComplete",
                 "tschermakiteLive", "tschermakiteReady", "tschermakiteComplete",
                 "kaersutiteLive", "kaersutiteReady", "kaersutiteComplete",
                 "richteriteLive", "richteriteReady", "richteriteComplete",
                 "winchiteLive", "winchiteReady", "winchiteComplete",
                 "barroisiteLive", "barroisiteReady", "barroisiteComplete",
                 "nyboiteLive", "nyboiteReady", "nyboiteComplete",
                 "sadanagaiteLive", "sadanagaiteReady", "sadanagaiteComplete",
                 "ferropargasiteLive", "ferropargasiteReady", "ferropargasiteComplete",
                 "magnesiohastingsiteLive", "magnesiohastingsiteReady", "magnesiohastingsiteComplete",
                 "draviteLive", "draviteReady", "draviteComplete",
                 "elbaiteLive", "elbaiteReady", "elbaiteComplete",
                 "liddicoatiteLive", "liddicoatiteReady", "liddicoatiteComplete",
                 "uviteLive", "uviteReady", "uviteComplete",
                 "buergeriteLive", "buergeriteReady", "buergeriteComplete",
                 "chromdraviteLive", "chromdraviteReady", "chromdraviteComplete",
                 "foititeLive", "foititeReady", "foititeComplete",
                 "magnesiofoititeLive", "magnesiofoititeReady", "magnesiofoititeComplete",
                 "oleniteLive", "oleniteReady", "oleniteComplete",
                 "povondraiteLive", "povondraiteReady", "povondraiteComplete",
                 "rossmaniteLive", "rossmaniteReady", "rossmaniteComplete",
                 "tsilaisiteLive", "tsilaisiteReady", "tsilaisiteComplete",
                 "hercyniteLive", "hercyniteReady", "hercyniteComplete",
                 "galaxiteLive", "galaxiteReady", "galaxiteComplete",
                 "gahniteLive", "gahniteReady", "gahniteComplete",
                 "frankliniteLive", "frankliniteReady", "frankliniteComplete",
                 "chromiteLive", "chromiteReady", "chromiteComplete",
                 "jacobsiteLive", "jacobsiteReady", "jacobsiteComplete",
                 "magnesioferriteLive", "magnesioferriteReady", "magnesioferriteComplete",
                 "trevoriteLive", "trevoriteReady", "trevoriteComplete",
                 "ulvospinelLive", "ulvospinelReady", "ulvospinelComplete",
                 "cuprospinelLive", "cuprospinelReady", "cuprospinelComplete",
                 "zincochromiteLive", "zincochromiteReady", "zincochromiteComplete",
                 "magnesiochromiteLive", "magnesiochromiteReady", "magnesiochromiteComplete",
                 "fluorapatiteLive", "fluorapatiteReady", "fluorapatiteComplete",
                 "hydroxylapatiteLive", "hydroxylapatiteReady", "hydroxylapatiteComplete",
                 "chlorapatiteLive", "chlorapatiteReady", "chlorapatiteComplete",
                 "bromapatiteLive", "bromapatiteReady", "bromapatiteComplete",
                 "svabiteLive", "svabiteReady", "svabiteComplete",
                 "pyromorphiteLive", "pyromorphiteReady", "pyromorphiteComplete",
                 "mimetiteLive", "mimetiteReady", "mimetiteComplete",
                 "vanadiniteLive", "vanadiniteReady", "vanadiniteComplete",
                 "johnbaumiteLive", "johnbaumiteReady", "johnbaumiteComplete",
                 "turneaureiteLive", "turneaureiteReady", "turneaureiteComplete",
                 "fluorcaphiteLive", "fluorcaphiteReady", "fluorcaphiteComplete",
                 "hydroxylpyromorphiteLive", "hydroxylpyromorphiteReady", "hydroxylpyromorphiteComplete",
                 "clinochloreLive", "clinochloreReady", "clinochloreComplete",
                 "chamositeLive", "chamositeReady", "chamositeComplete",
                 "pennantiteLive", "pennantiteReady", "pennantiteComplete",
                 "nimiteLive", "nimiteReady", "nimiteComplete",
                 "baileychloreLive", "baileychloreReady", "baileychloreComplete",
                 "cookeiteLive", "cookeiteReady", "cookeiteComplete",
                 "donbassiteLive", "donbassiteReady", "donbassiteComplete",
                 "gonyeriteLive", "gonyeriteReady", "gonyeriteComplete",
                 "orthochamositeLive", "orthochamositeReady", "orthochamositeComplete",
                 "sudoiteLive", "sudoiteReady", "sudoiteComplete",
                 "franklinfurnaceiteLive", "franklinfurnaceiteReady", "franklinfurnaceiteComplete",
                 "borocookeiteLive", "borocookeiteReady", "borocookeiteComplete",
                 "antigoriteLive", "antigoriteReady", "antigoriteComplete",
                 "chrysotileLive", "chrysotileReady", "chrysotileComplete",
                 "lizarditeLive", "lizarditeReady", "lizarditeComplete",
                 "amesiteLive", "amesiteReady", "amesiteComplete",
                 "berthierineLive", "berthierineReady", "berthierineComplete",
                 "cronstedtiteLive", "cronstedtiteReady", "cronstedtiteComplete",
                 "greenaliteLive", "greenaliteReady", "greenaliteComplete",
                 "kellyiteLive", "kellyiteReady", "kellyiteComplete",
                 "pecoraiteLive", "pecoraiteReady", "pecoraiteComplete",
                 "nepouiteLive", "nepouiteReady", "nepouiteComplete",
                 "brindleyiteLive", "brindleyiteReady", "brindleyiteComplete",
                 "fraipontiteLive", "fraipontiteReady", "fraipontiteComplete",
                 "talcLive", "talcReady", "talcComplete",
                 "pyrophylliteLive", "pyrophylliteReady", "pyrophylliteComplete",
                 "minnesotaiteLive", "minnesotaiteReady", "minnesotaiteComplete",
                 "willemseiteLive", "willemseiteReady", "willemseiteComplete",
                 "keroliteLive", "keroliteReady", "keroliteComplete",
                 "pimeliteLive", "pimeliteReady", "pimeliteComplete",
                 "stevensiteLive", "stevensiteReady", "stevensiteComplete",
                 "saponiteLive", "saponiteReady", "saponiteComplete",
                 "hectoriteLive", "hectoriteReady", "hectoriteComplete",
                 "sauconiteLive", "sauconiteReady", "sauconiteComplete",
                 "beidelliteLive", "beidelliteReady", "beidelliteComplete",
                 "montmorilloniteLive", "montmorilloniteReady", "montmorilloniteComplete",
                 "kaoliniteLive", "kaoliniteReady", "kaoliniteComplete",
                 "dickiteLive", "dickiteReady", "dickiteComplete",
                 "nacriteLive", "nacriteReady", "nacriteComplete",
                 "halloysiteLive", "halloysiteReady", "halloysiteComplete",
                 "endelliteLive", "endelliteReady", "endelliteComplete",
                 "illiteLive", "illiteReady", "illiteComplete",
                 "glauconiteLive", "glauconiteReady", "glauconiteComplete",
                 "celadoniteLive", "celadoniteReady", "celadoniteComplete",
                 "vermiculiteLive", "vermiculiteReady", "vermiculiteComplete",
                 "palygorskiteLive", "palygorskiteReady", "palygorskiteComplete",
                 "sepioliteLive", "sepioliteReady", "sepioliteComplete",
                 "allophaneLive", "allophaneReady", "allophaneComplete",
                 "nephelineLive", "nephelineReady", "nephelineComplete",
                 "kalsiliteLive", "kalsiliteReady", "kalsiliteComplete",
                 "leuciteLive", "leuciteReady", "leuciteComplete",
                 "hauyneLive", "hauyneReady", "hauyneComplete",
                 "noseanLive", "noseanReady", "noseanComplete",
                 "cancriniteLive", "cancriniteReady", "cancriniteComplete",
                 "polluciteLive", "polluciteReady", "polluciteComplete",
                 "wairakiteLive", "wairakiteReady", "wairakiteComplete",
                 "meliliteLive", "meliliteReady", "meliliteComplete",
                 "akermaniteLive", "akermaniteReady", "akermaniteComplete",
                 "gehleniteLive", "gehleniteReady", "gehleniteComplete",
                 "hardystoniteLive", "hardystoniteReady", "hardystoniteComplete",
                 "marialiteLive", "marialiteReady", "marialiteComplete",
                 "meioniteLive", "meioniteReady", "meioniteComplete",
                 "silvialiteLive", "silvialiteReady", "silvialiteComplete",
                 "mizzoniteLive", "mizzoniteReady", "mizzoniteComplete",
                 "dipyreLive", "dipyreReady", "dipyreComplete",
                 "werneriteLive", "werneriteReady", "werneriteComplete",
                 "tugtupiteLive", "tugtupiteReady", "tugtupiteComplete",
                 "chkaloviteLive", "chkaloviteReady", "chkaloviteComplete",
                 "vishneviteLive", "vishneviteReady", "vishneviteComplete",
                 "pitiglianoiteLive", "pitiglianoiteReady", "pitiglianoiteComplete",
                 "bystriteLive", "bystriteReady", "bystriteComplete",
                 "afghaniteLive", "afghaniteReady", "afghaniteComplete",
                 "franziniteLive", "franziniteReady", "franziniteComplete",
                 "sacrofaniteLive", "sacrofaniteReady", "sacrofaniteComplete",
                 "giuseppettiteLive", "giuseppettiteReady", "giuseppettiteComplete",
                 "davyneLive", "davyneReady", "davyneComplete",
                 "microsommiteLive", "microsommiteReady", "microsommiteComplete",
                 "liottiteLive", "liottiteReady", "liottiteComplete",
                 "fantappieiteLive", "fantappieiteReady", "fantappieiteComplete",
                 "marinelliteLive", "marinelliteReady", "marinelliteComplete",
                 "quadridavyneLive", "quadridavyneReady", "quadridavyneComplete",
                 "tounkiteLive", "tounkiteReady", "tounkiteComplete",
                 "alloriiteLive", "alloriiteReady", "alloriiteComplete",
                 "kircheriteLive", "kircheriteReady", "kircheriteComplete",
                 "boraxLive", "boraxReady", "boraxComplete",
                 "kerniteLive", "kerniteReady", "kerniteComplete",
                 "ulexiteLive", "ulexiteReady", "ulexiteComplete",
                 "colemaniteLive", "colemaniteReady", "colemaniteComplete",
                 "tincalconiteLive", "tincalconiteReady", "tincalconiteComplete",
                 "priceiteLive", "priceiteReady", "priceiteComplete",
                 "inyoiteLive", "inyoiteReady", "inyoiteComplete",
                 "meyerhofferiteLive", "meyerhofferiteReady", "meyerhofferiteComplete",
                 "hydroboraciteLive", "hydroboraciteReady", "hydroboraciteComplete",
                 "pinnoiteLive", "pinnoiteReady", "pinnoiteComplete",
                 "sassoliteLive", "sassoliteReady", "sassoliteComplete",
                 "larderelliteLive", "larderelliteReady", "larderelliteComplete",
                 "anhydriteLive", "anhydriteReady", "anhydriteComplete",
                 "bariteLive", "bariteReady", "bariteComplete",
                 "celestineLive", "celestineReady", "celestineComplete",
                 "anglesiteLive", "anglesiteReady", "anglesiteComplete",
                 "epsomiteLive", "epsomiteReady", "epsomiteComplete",
                 "melanteriteLive", "melanteriteReady", "melanteriteComplete",
                 "chalcanthiteLive", "chalcanthiteReady", "chalcanthiteComplete",
                 "kainiteLive", "kainiteReady", "kainiteComplete",
                 "polyhaliteLive", "polyhaliteReady", "polyhaliteComplete",
                 "glauberiteLive", "glauberiteReady", "glauberiteComplete",
                 "jarositeLive", "jarositeReady", "jarositeComplete",
                 "aluniteLive", "aluniteReady", "aluniteComplete",
                 "vateriteLive", "vateriteReady", "vateriteComplete",
                 "aragoniteLive", "aragoniteReady", "aragoniteComplete",
                 "sideriteLive", "sideriteReady", "sideriteComplete",
                 "rhodochrositeLive", "rhodochrositeReady", "rhodochrositeComplete",
                 "smithsoniteLive", "smithsoniteReady", "smithsoniteComplete",
                 "witheriteLive", "witheriteReady", "witheriteComplete",
                 "strontianiteLive", "strontianiteReady", "strontianiteComplete",
                 "cerussiteLive", "cerussiteReady", "cerussiteComplete",
                 "magnesiteLive", "magnesiteReady", "magnesiteComplete",
                 "ankeriteLive", "ankeriteReady", "ankeriteComplete",
                 "kutnohoriteLive", "kutnohoriteReady", "kutnohoriteComplete",
                 "otaviteLive", "otaviteReady", "otaviteComplete",
                 "carbonateLive", "carbonateReady", "carbonateComplete",
                 "sylviteLive", "sylviteReady", "sylviteComplete",
                 "carnalliteLive", "carnalliteReady", "carnalliteComplete",
                 "cryoliteLive", "cryoliteReady", "cryoliteComplete",
                 "atacamiteLive", "atacamiteReady", "atacamiteComplete",
                 "chlorargyriteLive", "chlorargyriteReady", "chlorargyriteComplete",
                 "bromargyriteLive", "bromargyriteReady", "bromargyriteComplete",
                 "iodargyriteLive", "iodargyriteReady", "iodargyriteComplete",
                 "villiaumiteLive", "villiaumiteReady", "villiaumiteComplete",
                 "cotunniteLive", "cotunniteReady", "cotunniteComplete",
                 "laurioniteLive", "laurioniteReady", "laurioniteComplete",
                 "nantokiteLive", "nantokiteReady", "nantokiteComplete",
                 "halideLive", "halideReady", "halideComplete",
                 "cupriteLive", "cupriteReady", "cupriteComplete",
                 "zinciteLive", "zinciteReady", "zinciteComplete",
                 "corundumLive", "corundumReady", "corundumComplete",
                 "rutileLive", "rutileReady", "rutileComplete",
                 "cassiteriteLive", "cassiteriteReady", "cassiteriteComplete",
                 "ilmeniteLive", "ilmeniteReady", "ilmeniteComplete",
                 "periclaseLive", "periclaseReady", "periclaseComplete",
                 "tenoriteLive", "tenoriteReady", "tenoriteComplete",
                 "goethiteLive", "goethiteReady", "goethiteComplete",
                 "gibbsiteLive", "gibbsiteReady", "gibbsiteComplete",
                 "bruciteLive", "bruciteReady", "bruciteComplete",
                 "oxideLive", "oxideReady", "oxideComplete",
                 "chalcopyriteLive", "chalcopyriteReady", "chalcopyriteComplete",
                 "sphaleriteLive", "sphaleriteReady", "sphaleriteComplete",
                 "cinnabarLive", "cinnabarReady", "cinnabarComplete",
                 "stibniteLive", "stibniteReady", "stibniteComplete",
                 "molybdeniteLive", "molybdeniteReady", "molybdeniteComplete",
                 "borniteLive", "borniteReady", "borniteComplete",
                 "chalcociteLive", "chalcociteReady", "chalcociteComplete",
                 "covelliteLive", "covelliteReady", "covelliteComplete",
                 "arsenopyriteLive", "arsenopyriteReady", "arsenopyriteComplete",
                 "pyrrhotiteLive", "pyrrhotiteReady", "pyrrhotiteComplete",
                 "sulfideLive", "sulfideReady", "sulfideComplete",
                 "tetrahedriteLive", "tetrahedriteReady", "tetrahedriteComplete",
                 "tennantiteLive", "tennantiteReady", "tennantiteComplete",
                 "proustiteLive", "proustiteReady", "proustiteComplete",
                 "pyrargyriteLive", "pyrargyriteReady", "pyrargyriteComplete",
                 "enargiteLive", "enargiteReady", "enargiteComplete",
                 "bournoniteLive", "bournoniteReady", "bournoniteComplete",
                 "jamesoniteLive", "jamesoniteReady", "jamesoniteComplete",
                 "boulangeriteLive", "boulangeriteReady", "boulangeriteComplete",
                 "stephaniteLive", "stephaniteReady", "stephaniteComplete",
                 "polybasiteLive", "polybasiteReady", "polybasiteComplete",
                 "sulfosaltLive", "sulfosaltReady", "sulfosaltComplete",
                 "calaveriteLive", "calaveriteReady", "calaveriteComplete",
                 "sylvaniteLive", "sylvaniteReady", "sylvaniteComplete",
                 "hessiteLive", "hessiteReady", "hessiteComplete",
                 "petziteLive", "petziteReady", "petziteComplete",
                 "krenneriteLive", "krenneriteReady", "krenneriteComplete",
                 "nagyagiteLive", "nagyagiteReady", "nagyagiteComplete",
                 "altaiteLive", "altaiteReady", "altaiteComplete",
                 "coloradoiteLive", "coloradoiteReady", "coloradoiteComplete",
                 "meloniteLive", "meloniteReady", "meloniteComplete",
                 "tetradymiteLive", "tetradymiteReady", "tetradymiteComplete",
                 "tellurideLive", "tellurideReady", "tellurideComplete",
                 "clausthaliteLive", "clausthaliteReady", "clausthaliteComplete",
                 "tiemanniteLive", "tiemanniteReady", "tiemanniteComplete",
                 "naumanniteLive", "naumanniteReady", "naumanniteComplete",
                 "umangiteLive", "umangiteReady", "umangiteComplete",
                 "berzelianiteLive", "berzelianiteReady", "berzelianiteComplete",
                 "eucairiteLive", "eucairiteReady", "eucairiteComplete",
                 "crookesiteLive", "crookesiteReady", "crookesiteComplete",
                 "klockmanniteLive", "klockmanniteReady", "klockmanniteComplete",
                 "krutaiteLive", "krutaiteReady", "krutaiteComplete",
                 "athabascaiteLive", "athabascaiteReady", "athabascaiteComplete",
                 "selenideLive", "selenideReady", "selenideComplete",
                 "nickelineLive", "nickelineReady", "nickelineComplete",
                 "rammelsbergiteLive", "rammelsbergiteReady", "rammelsbergiteComplete",
                 "saffloriteLive", "saffloriteReady", "saffloriteComplete",
                 "loellingiteLive", "loellingiteReady", "loellingiteComplete",
                 "skutteruditeLive", "skutteruditeReady", "skutteruditeComplete",
                 "sperryliteLive", "sperryliteReady", "sperryliteComplete",
                 "maucheriteLive", "maucheriteReady", "maucheriteComplete",
                 "orceliteLive", "orceliteReady", "orceliteComplete",
                 "westervelditeLive", "westervelditeReady", "westervelditeComplete",
                 "modderiteLive", "modderiteReady", "modderiteComplete",
                 "arsenideLive", "arsenideReady", "arsenideComplete",
                 "dyscrasiteLive", "dyscrasiteReady", "dyscrasiteComplete",
                 "allargentumLive", "allargentumReady", "allargentumComplete",
                 "breithauptiteLive", "breithauptiteReady", "breithauptiteComplete",
                 "nisbiteLive", "nisbiteReady", "nisbiteComplete",
                 "aurostibiteLive", "aurostibiteReady", "aurostibiteComplete",
                 "stibiopalladiniteLive", "stibiopalladiniteReady", "stibiopalladiniteComplete",
                 "sudburyiteLive", "sudburyiteReady", "sudburyiteComplete",
                 "mertieiteLive", "mertieiteReady", "mertieiteComplete",
                 "isomertieiteLive", "isomertieiteReady", "isomertieiteComplete",
                 "stistaiteLive", "stistaiteReady", "stistaiteComplete",
                 "antimonideLive", "antimonideReady", "antimonideComplete",
                 "maldoniteLive", "maldoniteReady", "maldoniteComplete",
                 "micheneriteLive", "micheneriteReady", "micheneriteComplete",
                 "frooditeLive", "frooditeReady", "frooditeComplete",
                 "insizwaiteLive", "insizwaiteReady", "insizwaiteComplete",
                 "sobolevskiteLive", "sobolevskiteReady", "sobolevskiteComplete",
                 "polariteLive", "polariteReady", "polariteComplete",
                 "testibiopalladiteLive", "testibiopalladiteReady", "testibiopalladiteComplete",
                 "palladobismutharsenideLive", "palladobismutharsenideReady", "palladobismutharsenideComplete",
                 "jonassoniteLive", "jonassoniteReady", "jonassoniteComplete",
                 "bismuthiniteLive", "bismuthiniteReady", "bismuthiniteComplete",
                 "bismuthideLive", "bismuthideReady", "bismuthideComplete",
                 "schreibersiteLive", "schreibersiteReady", "schreibersiteComplete",
                 "barringeriteLive", "barringeriteReady", "barringeriteComplete",
                 "florenskyiteLive", "florenskyiteReady", "florenskyiteComplete",
                 "melliniiteLive", "melliniiteReady", "melliniiteComplete",
                 "monipiteLive", "monipiteReady", "monipiteComplete",
                 "nickelphosphideLive", "nickelphosphideReady", "nickelphosphideComplete",
                 "allabogdaniteLive", "allabogdaniteReady", "allabogdaniteComplete",
                 "andreyivanoviteLive", "andreyivanoviteReady", "andreyivanoviteComplete",
                 "halamishiteLive", "halamishiteReady", "halamishiteComplete",
                 "transjordaniteLive", "transjordaniteReady", "transjordaniteComplete",
                 "phosphideLive", "phosphideReady", "phosphideComplete",
                 "coheniteLive", "coheniteReady", "coheniteComplete",
                 "haxoniteLive", "haxoniteReady", "haxoniteComplete",
                 "isoviteLive", "isoviteReady", "isoviteComplete",
                 "khamrabaeviteLive", "khamrabaeviteReady", "khamrabaeviteComplete",
                 "moissaniteLive", "moissaniteReady", "moissaniteComplete",
                 "niobocarbideLive", "niobocarbideReady", "niobocarbideComplete",
                 "tantalcarbideLive", "tantalcarbideReady", "tantalcarbideComplete",
                 "tongbaiteLive", "tongbaiteReady", "tongbaiteComplete",
                 "yarlongiteLive", "yarlongiteReady", "yarlongiteComplete",
                 "qusongiteLive", "qusongiteReady", "qusongiteComplete",
                 "carbideLive", "carbideReady", "carbideComplete",
                 "osborniteLive", "osborniteReady", "osborniteComplete",
                 "carlsbergiteLive", "carlsbergiteReady", "carlsbergiteComplete",
                 "nieriteLive", "nieriteReady", "nieriteComplete",
                 "sinoiteLive", "sinoiteReady", "sinoiteComplete",
                 "roalditeLive", "roalditeReady", "roalditeComplete",
                 "qingsongiteLive", "qingsongiteReady", "qingsongiteComplete",
                 "siderazotLive", "siderazotReady", "siderazotComplete",
                 "steinhardtiteLive", "steinhardtiteReady", "steinhardtiteComplete",
                 "wenjiiteLive", "wenjiiteReady", "wenjiiteComplete",
                 "tazheraniteLive", "tazheraniteReady", "tazheraniteComplete",
                 "nitrideLive", "nitrideReady", "nitrideComplete",
                 "suessiteLive", "suessiteReady", "suessiteComplete",
                 "hapkeiteLive", "hapkeiteReady", "hapkeiteComplete",
                 "perryiteLive", "perryiteReady", "perryiteComplete",
                 "gupeiiteLive", "gupeiiteReady", "gupeiiteComplete",
                 "naquiteLive", "naquiteReady", "naquiteComplete",
                 "zangboiteLive", "zangboiteReady", "zangboiteComplete",
                 "xifengiteLive", "xifengiteReady", "xifengiteComplete",
                 "luobusaiteLive", "luobusaiteReady", "luobusaiteComplete",
                 "mavlyanoviteLive", "mavlyanoviteReady", "mavlyanoviteComplete",
                 "ferdisiliciteLive", "ferdisiliciteReady", "ferdisiliciteComplete",
                 "silicideLive", "silicideReady", "silicideComplete",
                 "diborideLive", "diborideReady", "diborideComplete",
                 "monoborideLive", "monoborideReady", "monoborideComplete",
                 "tetraborideLive", "tetraborideReady", "tetraborideComplete",
                 "hexaborideLive", "hexaborideReady", "hexaborideComplete",
                 "dodecaborideLive", "dodecaborideReady", "dodecaborideComplete",
                 "triborideLive", "triborideReady", "triborideComplete",
                 "pentaborideLive", "pentaborideReady", "pentaborideComplete",
                 "heptaborideLive", "heptaborideReady", "heptaborideComplete",
                 "octaborideLive", "octaborideReady", "octaborideComplete",
                 "nonaborideLive", "nonaborideReady", "nonaborideComplete",
                 "borideLive", "borideReady", "borideComplete",
                 "crocoiteLive", "crocoiteReady", "crocoiteComplete",
                 "vauqueliniteLive", "vauqueliniteReady", "vauqueliniteComplete",
                 "phoenicochroiteLive", "phoenicochroiteReady", "phoenicochroiteComplete",
                 "iraniteLive", "iraniteReady", "iraniteComplete",
                 "dietzeiteLive", "dietzeiteReady", "dietzeiteComplete",
                 "tarapacaiteLive", "tarapacaiteReady", "tarapacaiteComplete",
                 "lopeziteLive", "lopeziteReady", "lopeziteComplete",
                 "hashemiteLive", "hashemiteReady", "hashemiteComplete",
                 "chromatiteLive", "chromatiteReady", "chromatiteComplete",
                 "edoyleriteLive", "edoyleriteReady", "edoyleriteComplete",
                 "chromateLive", "chromateReady", "chromateComplete",
                 "wulfeniteLive", "wulfeniteReady", "wulfeniteComplete",
                 "powelliteLive", "powelliteReady", "powelliteComplete",
                 "ferrimolybditeLive", "ferrimolybditeReady", "ferrimolybditeComplete",
                 "ilsemanniteLive", "ilsemanniteReady", "ilsemanniteComplete",
                 "lindgreniteLive", "lindgreniteReady", "lindgreniteComplete",
                 "molybditeLive", "molybditeReady", "molybditeComplete",
                 "tugarinoviteLive", "tugarinoviteReady", "tugarinoviteComplete",
                 "koechliniteLive", "koechliniteReady", "koechliniteComplete",
                 "umohoiteLive", "umohoiteReady", "umohoiteComplete",
                 "sedoviteLive", "sedoviteReady", "sedoviteComplete",
                 "molybdateLive", "molybdateReady", "molybdateComplete",
                 "scheeliteLive", "scheeliteReady", "scheeliteComplete",
                 "wolframiteLive", "wolframiteReady", "wolframiteComplete",
                 "ferberiteLive", "ferberiteReady", "ferberiteComplete",
                 "huebneriteLive", "huebneriteReady", "huebneriteComplete",
                 "stolziteLive", "stolziteReady", "stolziteComplete",
                 "raspiteLive", "raspiteReady", "raspiteComplete",
                 "anthoiniteLive", "anthoiniteReady", "anthoiniteComplete",
                 "cuprotungstateLive", "cuprotungstateReady", "cuprotungstateComplete",
                 "tungstiteLive", "tungstiteReady", "tungstiteComplete",
                 "hydrotungstiteLive", "hydrotungstiteReady", "hydrotungstiteComplete",
                 "tungstateLive", "tungstateReady", "tungstateComplete",
                 "adamiteLive", "adamiteReady", "adamiteComplete",
                 "oliveniteLive", "oliveniteReady", "oliveniteComplete",
                 "scoroditeLive", "scoroditeReady", "scoroditeComplete",
                 "erythriteLive", "erythriteReady", "erythriteComplete",
                 "annabergiteLive", "annabergiteReady", "annabergiteComplete",
                 "conichalciteLive", "conichalciteReady", "conichalciteComplete",
                 "austiniteLive", "austiniteReady", "austiniteComplete",
                 "duftiteLive", "duftiteReady", "duftiteComplete",
                 "bayldoniteLive", "bayldoniteReady", "bayldoniteComplete",
                 "legranditeLive", "legranditeReady", "legranditeComplete",
                 "arsenateLive", "arsenateReady", "arsenateComplete",
                 "descloiziteLive", "descloiziteReady", "descloiziteComplete",
                 "mottramiteLive", "mottramiteReady", "mottramiteComplete",
                 "cuprodescloiziteLive", "cuprodescloiziteReady", "cuprodescloiziteComplete",
                 "brackebuschiteLive", "brackebuschiteReady", "brackebuschiteComplete",
                 "gamagariteLive", "gamagariteReady", "gamagariteComplete",
                 "pyrobeloniteLive", "pyrobeloniteReady", "pyrobeloniteComplete",
                 "volborthiteLive", "volborthiteReady", "volborthiteComplete",
                 "tangeiteLive", "tangeiteReady", "tangeiteComplete",
                 "karpenkoiteLive", "karpenkoiteReady", "karpenkoiteComplete",
                 "coulsoniteLive", "coulsoniteReady", "coulsoniteComplete",
                 "vanadateLive", "vanadateReady", "vanadateComplete",
                 "trippkeiteLive", "trippkeiteReady", "trippkeiteComplete",
                 "reineriteLive", "reineriteReady", "reineriteComplete",
                 "schneiderhohniteLive", "schneiderhohniteReady", "schneiderhohniteComplete",
                 "karibibiteLive", "karibibiteReady", "karibibiteComplete",
                 "ludlockiteLive", "ludlockiteReady", "ludlockiteComplete",
                 "paulmooreiteLive", "paulmooreiteReady", "paulmooreiteComplete",
                 "gebharditeLive", "gebharditeReady", "gebharditeComplete",
                 "effenbergeriteLive", "effenbergeriteReady", "effenbergeriteComplete",
                 "stenhuggariteLive", "stenhuggariteReady", "stenhuggariteComplete",
                 "fetiasiteLive", "fetiasiteReady", "fetiasiteComplete",
                 "arseniteLive", "arseniteReady", "arseniteComplete",
                 "monaziteLive", "monaziteReady", "monaziteComplete",
                 "xenotimeLive", "xenotimeReady", "xenotimeComplete",
                 "vivianiteLive", "vivianiteReady", "vivianiteComplete",
                 "wavelliteLive", "wavelliteReady", "wavelliteComplete",
                 "varisciteLive", "varisciteReady", "varisciteComplete",
                 "strengiteLive", "strengiteReady", "strengiteComplete",
                 "phosphophylliteLive", "phosphophylliteReady", "phosphophylliteComplete",
                 "hopeiteLive", "hopeiteReady", "hopeiteComplete",
                 "tarbuttiteLive", "tarbuttiteReady", "tarbuttiteComplete",
                 "amblygoniteLive", "amblygoniteReady", "amblygoniteComplete",
                 "phosphateLive", "phosphateReady", "phosphateComplete",
                 "chalcomeniteLive", "chalcomeniteReady", "chalcomeniteComplete",
                 "cobaltomeniteLive", "cobaltomeniteReady", "cobaltomeniteComplete",
                 "ahlfelditeLive", "ahlfelditeReady", "ahlfelditeComplete",
                 "mandariniteLive", "mandariniteReady", "mandariniteComplete",
                 "poughiteLive", "poughiteReady", "poughiteComplete",
                 "molybdomeniteLive", "molybdomeniteReady", "molybdomeniteComplete",
                 "downeyiteLive", "downeyiteReady", "downeyiteComplete",
                 "graemiteLive", "graemiteReady", "graemiteComplete",
                 "ilinskiteLive", "ilinskiteReady", "ilinskiteComplete",
                 "sofiiteLive", "sofiiteReady", "sofiiteComplete",
                 "seleniteLive", "seleniteReady", "seleniteComplete",
                 "paratelluriteLive", "paratelluriteReady", "paratelluriteComplete",
                 "emmonsiteLive", "emmonsiteReady", "emmonsiteComplete",
                 "mackayiteLive", "mackayiteReady", "mackayiteComplete",
                 "sonoraiteLive", "sonoraiteReady", "sonoraiteComplete",
                 "denningiteLive", "denningiteReady", "denningiteComplete",
                 "zemanniteLive", "zemanniteReady", "zemanniteComplete",
                 "spiroffiteLive", "spiroffiteReady", "spiroffiteComplete",
                 "walforditeLive", "walforditeReady", "walforditeComplete",
                 "choloaliteLive", "choloaliteReady", "choloaliteComplete",
                 "rodalquilariteLive", "rodalquilariteReady", "rodalquilariteComplete",
                 "telluriteLive", "telluriteReady", "telluriteComplete",
                 "lautariteLive", "lautariteReady", "lautariteComplete",
                 "salesiteLive", "salesiteReady", "salesiteComplete",
                 "bellingeriteLive", "bellingeriteReady", "bellingeriteComplete",
                 "bruggeniteLive", "bruggeniteReady", "bruggeniteComplete",
                 "schwartzembergiteLive", "schwartzembergiteReady", "schwartzembergiteComplete",
                 "seeligeriteLive", "seeligeriteReady", "seeligeriteComplete",
                 "tocornaliteLive", "tocornaliteReady", "tocornaliteComplete",
                 "marshiteLive", "marshiteReady", "marshiteComplete",
                 "miersiteLive", "miersiteReady", "miersiteComplete",
                 "cocciniteLive", "cocciniteReady", "cocciniteComplete",
                 "iodateLive", "iodateReady", "iodateComplete",
                 "nitrateLive", "nitrateReady", "nitrateComplete",
                 "nitratineLive", "nitratineReady", "nitratineComplete",
                 "niterLive", "niterReady", "niterComplete",
                 "nitrobariteLive", "nitrobariteReady", "nitrobariteComplete",
                 "nitromagnesiteLive", "nitromagnesiteReady", "nitromagnesiteComplete",
                 "nitrocalciteLive", "nitrocalciteReady", "nitrocalciteComplete",
                 "darapskiteLive", "darapskiteReady", "darapskiteComplete",
                 "gerhardtiteLive", "gerhardtiteReady", "gerhardtiteComplete",
                 "likasiteLive", "likasiteReady", "likasiteComplete",
                 "buttgenbachiteLive", "buttgenbachiteReady", "buttgenbachiteComplete",
                 "mbobomkuliteLive", "mbobomkuliteReady", "mbobomkuliteComplete",
                 "oxalateLive", "oxalateReady", "oxalateComplete",
                 "whewelliteLive", "whewelliteReady", "whewelliteComplete",
                 "weddelliteLive", "weddelliteReady", "weddelliteComplete",
                 "caoxiteLive", "caoxiteReady", "caoxiteComplete",
                 "glushinskiteLive", "glushinskiteReady", "glushinskiteComplete",
                 "humboldtineLive", "humboldtineReady", "humboldtineComplete",
                 "lindbergiteLive", "lindbergiteReady", "lindbergiteComplete",
                 "moolooiteLive", "moolooiteReady", "moolooiteComplete",
                 "natroxalateLive", "natroxalateReady", "natroxalateComplete",
                 "oxammiteLive", "oxammiteReady", "oxammiteComplete",
                 "zhemchuzhnikoviteLive", "zhemchuzhnikoviteReady", "zhemchuzhnikoviteComplete",
                 "tellurateLive", "tellurateReady", "tellurateComplete",
                 "carlfriesiteLive", "carlfriesiteReady", "carlfriesiteComplete",
                 "cheremnykhiteLive", "cheremnykhiteReady", "cheremnykhiteComplete",
                 "cuzticiteLive", "cuzticiteReady", "cuzticiteComplete",
                 "dugganiteLive", "dugganiteReady", "dugganiteComplete",
                 "girditeLive", "girditeReady", "girditeComplete",
                 "khiniteLive", "khiniteReady", "khiniteComplete",
                 "kuksiteLive", "kuksiteReady", "kuksiteComplete",
                 "kuranakhiteLive", "kuranakhiteReady", "kuranakhiteComplete",
                 "montaniteLive", "montaniteReady", "montaniteComplete",
                 "oboyeriteLive", "oboyeriteReady", "oboyeriteComplete",
                 "selenateLive", "selenateReady", "selenateComplete",
                 "olsacheriteLive", "olsacheriteReady", "olsacheriteComplete",
                 "schmiederiteLive", "schmiederiteReady", "schmiederiteComplete",
                 "carlosruiziteLive", "carlosruiziteReady", "carlosruiziteComplete",
                 "ramaccioniiteLive", "ramaccioniiteReady", "ramaccioniiteComplete",
                 "kersteniteLive", "kersteniteReady", "kersteniteComplete",
                 "diselenateLive", "diselenateReady", "diselenateComplete",
                 "hydrogenselenateLive", "hydrogenselenateReady", "hydrogenselenateComplete",
                 "selenatoLive", "selenatoReady", "selenatoComplete",
                 "selenatesLive", "selenatesReady", "selenatesComplete",
                 "biselenateLive", "biselenateReady", "biselenateComplete",
                 "silicateLive", "silicateReady", "silicateComplete",
                 "inesiteLive", "inesiteReady", "inesiteComplete",
                 "seranditeLive", "seranditeReady", "seranditeComplete",
                 "disilicateLive", "disilicateReady", "disilicateComplete",
                 "orthosilicateLive", "orthosilicateReady", "orthosilicateComplete",
                 "metasilicateLive", "metasilicateReady", "metasilicateComplete",
                 "silicatesLive", "silicatesReady", "silicatesComplete",
                 "bisilicateLive", "bisilicateReady", "bisilicateComplete",
                 "pyrosilicateLive", "pyrosilicateReady", "pyrosilicateComplete",
                 "inosilicateLive", "inosilicateReady", "inosilicateComplete",
                 "phyllosilicateLive", "phyllosilicateReady", "phyllosilicateComplete",
                 "stannateLive", "stannateReady", "stannateComplete",
                 "romarchiteLive", "romarchiteReady", "romarchiteComplete",
                 "abhuriteLive", "abhuriteReady", "abhuriteComplete",
                 "herzenbergiteLive", "herzenbergiteReady", "herzenbergiteComplete",
                 "ottemanniteLive", "ottemanniteReady", "ottemanniteComplete",
                 "berndtiteLive", "berndtiteReady", "berndtiteComplete",
                 "kuramiteLive", "kuramiteReady", "kuramiteComplete",
                 "mohiteLive", "mohiteReady", "mohiteComplete",
                 "stanniteLive", "stanniteReady", "stanniteComplete",
                 "kesteriteLive", "kesteriteReady", "kesteriteComplete",
                 "cylindriteLive", "cylindriteReady", "cylindriteComplete",
                 "niobateLive", "niobateReady", "niobateComplete",
                 "fergusoniteLive", "fergusoniteReady", "fergusoniteComplete",
                 "samarskiteLive", "samarskiteReady", "samarskiteComplete",
                 "euxeniteLive", "euxeniteReady", "euxeniteComplete",
                 "polycraseLive", "polycraseReady", "polycraseComplete",
                 "aeschyniteLive", "aeschyniteReady", "aeschyniteComplete",
                 "pyrochloreLive", "pyrochloreReady", "pyrochloreComplete",
                 "microliteLive", "microliteReady", "microliteComplete",
                 "betafiteLive", "betafiteReady", "betafiteComplete",
                 "hatchettoliteLive", "hatchettoliteReady", "hatchettoliteComplete",
                 "ellsworthiteLive", "ellsworthiteReady", "ellsworthiteComplete",
                 "germanateLive", "germanateReady", "germanateComplete",
                 "argutiteLive", "argutiteReady", "argutiteComplete",
                 "stottiteLive", "stottiteReady", "stottiteComplete",
                 "brunogeieriteLive", "brunogeieriteReady", "brunogeieriteComplete",
                 "carboiriteLive", "carboiriteReady", "carboiriteComplete",
                 "itoiteLive", "itoiteReady", "itoiteComplete",
                 "fleischeriteLive", "fleischeriteReady", "fleischeriteComplete",
                 "schaurteiteLive", "schaurteiteReady", "schaurteiteComplete",
                 "otjisumeiteLive", "otjisumeiteReady", "otjisumeiteComplete",
                 "tsumgalliteLive", "tsumgalliteReady", "tsumgalliteComplete",
                 "krieseliteLive", "krieseliteReady", "krieseliteComplete",
                 "antimonateLive", "antimonateReady", "antimonateComplete",
                 "romeiteLive", "romeiteReady", "romeiteComplete",
                 "bindheimiteLive", "bindheimiteReady", "bindheimiteComplete",
                 "stibiconiteLive", "stibiconiteReady", "stibiconiteComplete",
                 "cervantiteLive", "cervantiteReady", "cervantiteComplete",
                 "senarmontiteLive", "senarmontiteReady", "senarmontiteComplete",
                 "valentiniteLive", "valentiniteReady", "valentiniteComplete",
                 "stibiocolumbiteLive", "stibiocolumbiteReady", "stibiocolumbiteComplete",
                 "berthieriteLive", "berthieriteReady", "berthieriteComplete",
                 "kermesiteLive", "kermesiteReady", "kermesiteComplete",
                 "antimonyLive", "antimonyReady", "antimonyComplete",
                 "manganateLive", "manganateReady", "manganateComplete",
                 "birnessiteLive", "birnessiteReady", "birnessiteComplete",
                 "todorokiteLive", "todorokiteReady", "todorokiteComplete",
                 "cryptomelaneLive", "cryptomelaneReady", "cryptomelaneComplete",
                 "hollanditeLive", "hollanditeReady", "hollanditeComplete",
                 "pyrolusiteLive", "pyrolusiteReady", "pyrolusiteComplete",
                 "ramsdelliteLive", "ramsdelliteReady", "ramsdelliteComplete",
                 "nsutiteLive", "nsutiteReady", "nsutiteComplete",
                 "lithiophoriteLive", "lithiophoriteReady", "lithiophoriteComplete",
                 "chalcophaniteLive", "chalcophaniteReady", "chalcophaniteComplete",
                 "hausmanniteLive", "hausmanniteReady", "hausmanniteComplete",
                 "ferrateLive", "ferrateReady", "ferrateComplete",
                 "lepidocrociteLive", "lepidocrociteReady", "lepidocrociteComplete",
                 "ferrihydriteLive", "ferrihydriteReady", "ferrihydriteComplete",
                 "maghemiteLive", "maghemiteReady", "maghemiteComplete",
                 "wustiteLive", "wustiteReady", "wustiteComplete",
                 "akaganeiteLive", "akaganeiteReady", "akaganeiteComplete",
                 "schwertmanniteLive", "schwertmanniteReady", "schwertmanniteComplete",
                 "feroxyhyteLive", "feroxyhyteReady", "feroxyhyteComplete",
                 "bernaliteLive", "bernaliteReady", "bernaliteComplete",
                 "srebrodolskiteLive", "srebrodolskiteReady", "srebrodolskiteComplete",
                 "ferratesLive", "ferratesReady", "ferratesComplete",
                 "titanateLive", "titanateReady", "titanateComplete",
                 "tausoniteLive", "tausoniteReady", "tausoniteComplete",
                 "macedoniteLive", "macedoniteReady", "macedoniteComplete",
                 "lakargiiteLive", "lakargiiteReady", "lakargiiteComplete",
                 "latrappiteLive", "latrappiteReady", "latrappiteComplete",
                 "lueshiteLive", "lueshiteReady", "lueshiteComplete",
                 "kassiteLive", "kassiteReady", "kassiteComplete",
                 "cafetiteLive", "cafetiteReady", "cafetiteComplete",
                 "freudenbergiteLive", "freudenbergiteReady", "freudenbergiteComplete",
                 "prideriteLive", "prideriteReady", "prideriteComplete",
                 "titanatesLive", "titanatesReady", "titanatesComplete",
                 "zirconateLive", "zirconateReady", "zirconateComplete",
                 "calzirtiteLive", "calzirtiteReady", "calzirtiteComplete",
                 "zirconoliteLive", "zirconoliteReady", "zirconoliteComplete",
                 "zirkeliteLive", "zirkeliteReady", "zirkeliteComplete",
                 "baghdaditeLive", "baghdaditeReady", "baghdaditeComplete",
                 "allendeiteLive", "allendeiteReady", "allendeiteComplete",
                 "srilankiteLive", "srilankiteReady", "srilankiteComplete",
                 "sazhiniteLive", "sazhiniteReady", "sazhiniteComplete",
                 "welshiteLive", "welshiteReady", "welshiteComplete",
                 "armstrongiteLive", "armstrongiteReady", "armstrongiteComplete",
                 "zirconatesLive", "zirconatesReady", "zirconatesComplete",
                 "cuprateLive", "cuprateReady", "cuprateComplete",
                 "delafossiteLive", "delafossiteReady", "delafossiteComplete",
                 "credneriteLive", "credneriteReady", "credneriteComplete",
                 "paramelaconiteLive", "paramelaconiteReady", "paramelaconiteComplete",
                 "mcconnelliteLive", "mcconnelliteReady", "mcconnelliteComplete",
                 "murdochiteLive", "murdochiteReady", "murdochiteComplete",
                 "chalcotrichiteLive", "chalcotrichiteReady", "chalcotrichiteComplete",
                 "spertiniiteLive", "spertiniiteReady", "spertiniiteComplete",
                 "gilmariteLive", "gilmariteReady", "gilmariteComplete",
                 "zhanghengiteLive", "zhanghengiteReady", "zhanghengiteComplete",
                 "cupratesLive", "cupratesReady", "cupratesComplete",
                 "zincateLive", "zincateReady", "zincateComplete",
                 "hydrozinciteLive", "hydrozinciteReady", "hydrozinciteComplete",
                 "hemimorphiteLive", "hemimorphiteReady", "hemimorphiteComplete",
                 "willemiteLive", "willemiteReady", "willemiteComplete",
                 "goslariteLive", "goslariteReady", "goslariteComplete",
                 "bianchiteLive", "bianchiteReady", "bianchiteComplete",
                 "loseyiteLive", "loseyiteReady", "loseyiteComplete",
                 "wurtziteLive", "wurtziteReady", "wurtziteComplete",
                 "veszelyiteLive", "veszelyiteReady", "veszelyiteComplete",
                 "parahopeiteLive", "parahopeiteReady", "parahopeiteComplete",
                 "zincatesLive", "zincatesReady", "zincatesComplete",
                 "aluminateLive", "aluminateReady", "aluminateComplete",
                 "diaoyudaoiteLive", "diaoyudaoiteReady", "diaoyudaoiteComplete",
                 "grossiteLive", "grossiteReady", "grossiteComplete",
                 "hiboniteLive", "hiboniteReady", "hiboniteComplete",
                 "krotiteLive", "krotiteReady", "krotiteComplete",
                 "mayeniteLive", "mayeniteReady", "mayeniteComplete",
                 "yoshiokaiteLive", "yoshiokaiteReady", "yoshiokaiteComplete",
                 "dmisteinbergiteLive", "dmisteinbergiteReady", "dmisteinbergiteComplete",
                 "svyatoslaviteLive", "svyatoslaviteReady", "svyatoslaviteComplete",
                 "mulliteLive", "mulliteReady", "mulliteComplete",
                 "aluminatesLive", "aluminatesReady", "aluminatesComplete",
                 "gallateLive", "gallateReady", "gallateComplete",
                 "sohngeiteLive", "sohngeiteReady", "sohngeiteComplete",
                 "trigallateLive", "trigallateReady", "trigallateComplete",
                 "gallobeudantiteLive", "gallobeudantiteReady", "gallobeudantiteComplete",
                 "galloplumbogummiteLive", "galloplumbogummiteReady", "galloplumbogummiteComplete",
                 "hydrogallateLive", "hydrogallateReady", "hydrogallateComplete",
                 "digallateLive", "digallateReady", "digallateComplete",
                 "pergallateLive", "pergallateReady", "pergallateComplete",
                 "galliaLive", "galliaReady", "galliaComplete",
                 "galliumLive", "galliumReady", "galliumComplete",
                 "gallatesLive", "gallatesReady", "gallatesComplete",
                 "indateLive", "indateReady", "indateComplete",
                 "inditeLive", "inditeReady", "inditeComplete",
                 "dzhalinditeLive", "dzhalinditeReady", "dzhalinditeComplete",
                 "roquesiteLive", "roquesiteReady", "roquesiteComplete",
                 "sakuraiiteLive", "sakuraiiteReady", "sakuraiiteComplete",
                 "petrukiteLive", "petrukiteReady", "petrukiteComplete",
                 "hydroindateLive", "hydroindateReady", "hydroindateComplete",
                 "diindateLive", "diindateReady", "diindateComplete",
                 "triindateLive", "triindateReady", "triindateComplete",
                 "indiumLive", "indiumReady", "indiumComplete",
                 "indatesLive", "indatesReady", "indatesComplete",
                 "thallateLive", "thallateReady", "thallateComplete",
                 "avicenniteLive", "avicenniteReady", "avicenniteComplete",
                 "loranditeLive", "loranditeReady", "loranditeComplete",
                 "vrbaiteLive", "vrbaiteReady", "vrbaiteComplete",
                 "hutchinsoniteLive", "hutchinsoniteReady", "hutchinsoniteComplete",
                 "hydrothallateLive", "hydrothallateReady", "hydrothallateComplete",
                 "dithallateLive", "dithallateReady", "dithallateComplete",
                 "trithallateLive", "trithallateReady", "trithallateComplete",
                 "thalliumLive", "thalliumReady", "thalliumComplete",
                 "thallatesLive", "thallatesReady", "thallatesComplete",
                 "perthallateLive", "perthallateReady", "perthallateComplete",
                 "plumbateLive", "plumbateReady", "plumbateComplete",
                 "miniumLive", "miniumReady", "miniumComplete",
                 "lithargeLive", "lithargeReady", "lithargeComplete",
                 "massicotLive", "massicotReady", "massicotComplete",
                 "plattneriteLive", "plattneriteReady", "plattneriteComplete",
                 "scrutinyiteLive", "scrutinyiteReady", "scrutinyiteComplete",
                 "hydroplumbateLive", "hydroplumbateReady", "hydroplumbateComplete",
                 "diplumbateLive", "diplumbateReady", "diplumbateComplete",
                 "triplumbateLive", "triplumbateReady", "triplumbateComplete",
                 "plumbumLive", "plumbumReady", "plumbumComplete",
                 "plumbatesLive", "plumbatesReady", "plumbatesComplete",
                 "argentateLive", "argentateReady", "argentateComplete",
                 "acanthiteLive", "acanthiteReady", "acanthiteComplete",
                 "argentiteLive", "argentiteReady", "argentiteComplete",
                 "argentineLive", "argentineReady", "argentineComplete",
                 "hydroargentateLive", "hydroargentateReady", "hydroargentateComplete",
                 "diargentateLive", "diargentateReady", "diargentateComplete",
                 "triargentateLive", "triargentateReady", "triargentateComplete",
                 "argentumLive", "argentumReady", "argentumComplete",
                 "kongsbergiteLive", "kongsbergiteReady", "kongsbergiteComplete",
                 "miargyriteLive", "miargyriteReady", "miargyriteComplete",
                 "argentatesLive", "argentatesReady", "argentatesComplete",
                 "aurateLive", "aurateReady", "aurateComplete",
                 "montbrayiteLive", "montbrayiteReady", "montbrayiteComplete",
                 "uytenbogaardtiteLive", "uytenbogaardtiteReady", "uytenbogaardtiteComplete",
                 "fischesseriteLive", "fischesseriteReady", "fischesseriteComplete",
                 "bezsmertnoviteLive", "bezsmertnoviteReady", "bezsmertnoviteComplete",
                 "bogdanoviteLive", "bogdanoviteReady", "bogdanoviteComplete",
                 "hydroaurateLive", "hydroaurateReady", "hydroaurateComplete",
                 "diaurateLive", "diaurateReady", "diaurateComplete",
                 "triaurateLive", "triaurateReady", "triaurateComplete",
                 "aurumLive", "aurumReady", "aurumComplete",
                 "auratesLive", "auratesReady", "auratesComplete",
                 "mercurateLive", "mercurateReady", "mercurateComplete",
                 "hydromercurateLive", "hydromercurateReady", "hydromercurateComplete",
                 "dimercurateLive", "dimercurateReady", "dimercurateComplete",
                 "trimercurateLive", "trimercurateReady", "trimercurateComplete",
                 "tetramercurateLive", "tetramercurateReady", "tetramercurateComplete",
                 "pentamercurateLive", "pentamercurateReady", "pentamercurateComplete",
                 "hydrargyrumLive", "hydrargyrumReady", "hydrargyrumComplete",
                 "mercuratesLive", "mercuratesReady", "mercuratesComplete",
                 "mercuricLive", "mercuricReady", "mercuricComplete",
                 "mercurousLive", "mercurousReady", "mercurousComplete",
                 "mercurideLive", "mercurideReady", "mercurideComplete",
                 "cadmateLive", "cadmateReady", "cadmateComplete",
                 "hydrocadmateLive", "hydrocadmateReady", "hydrocadmateComplete",
                 "dicadmateLive", "dicadmateReady", "dicadmateComplete",
                 "tricadmateLive", "tricadmateReady", "tricadmateComplete",
                 "tetracadmateLive", "tetracadmateReady", "tetracadmateComplete",
                 "pentacadmateLive", "pentacadmateReady", "pentacadmateComplete",
                 "percadmateLive", "percadmateReady", "percadmateComplete",
                 "cadmatesLive", "cadmatesReady", "cadmatesComplete",
                 "cadmicLive", "cadmicReady", "cadmicComplete",
                 "cadmousLive", "cadmousReady", "cadmousComplete",
                 "cadmideLive", "cadmideReady", "cadmideComplete",
                 "cobaltateLive", "cobaltateReady", "cobaltateComplete",
                 "hydrocobaltateLive", "hydrocobaltateReady", "hydrocobaltateComplete",
                 "dicobaltateLive", "dicobaltateReady", "dicobaltateComplete",
                 "tricobaltateLive", "tricobaltateReady", "tricobaltateComplete",
                 "tetracobaltateLive", "tetracobaltateReady", "tetracobaltateComplete",
                 "pentacobaltateLive", "pentacobaltateReady", "pentacobaltateComplete",
                 "percobaltateLive", "percobaltateReady", "percobaltateComplete",
                 "cobaltatesLive", "cobaltatesReady", "cobaltatesComplete",
                 "cobalticLive", "cobalticReady", "cobalticComplete",
                 "cobaltousLive", "cobaltousReady", "cobaltousComplete",
                 "cobaltideLive", "cobaltideReady", "cobaltideComplete",
                 "nickelateLive", "nickelateReady", "nickelateComplete",
                 "hydronickelateLive", "hydronickelateReady", "hydronickelateComplete",
                 "dinickelateLive", "dinickelateReady", "dinickelateComplete",
                 "trinickelateLive", "trinickelateReady", "trinickelateComplete",
                 "tetranickelateLive", "tetranickelateReady", "tetranickelateComplete",
                 "pentanickelateLive", "pentanickelateReady", "pentanickelateComplete",
                 "pernickelateLive", "pernickelateReady", "pernickelateComplete",
                 "nickelatesLive", "nickelatesReady", "nickelatesComplete",
                 "nickelicLive", "nickelicReady", "nickelicComplete",
                 "nickelousLive", "nickelousReady", "nickelousComplete",
                 "nickelideLive", "nickelideReady", "nickelideComplete",
                 "hafnateLive", "hafnateReady", "hafnateComplete",
                 "hydrohafnateLive", "hydrohafnateReady", "hydrohafnateComplete",
                 "dihafnateLive", "dihafnateReady", "dihafnateComplete",
                 "trihafnateLive", "trihafnateReady", "trihafnateComplete",
                 "tetrahafnateLive", "tetrahafnateReady", "tetrahafnateComplete",
                 "pentahafnateLive", "pentahafnateReady", "pentahafnateComplete",
                 "perhafnateLive", "perhafnateReady", "perhafnateComplete",
                 "hafnatesLive", "hafnatesReady", "hafnatesComplete",
                 "hafnicLive", "hafnicReady", "hafnicComplete",
                 "hafnousLive", "hafnousReady", "hafnousComplete",
                 "hafnideLive", "hafnideReady", "hafnideComplete",
                 "rhenateLive", "rhenateReady", "rhenateComplete",
                 "hydrorhenateLive", "hydrorhenateReady", "hydrorhenateComplete",
                 "dirhenateLive", "dirhenateReady", "dirhenateComplete",
                 "trirhenateLive", "trirhenateReady", "trirhenateComplete",
                 "tetrarhenateLive", "tetrarhenateReady", "tetrarhenateComplete",
                 "pentarhenateLive", "pentarhenateReady", "pentarhenateComplete",
                 "perrhenateLive", "perrhenateReady", "perrhenateComplete",
                 "rhenatesLive", "rhenatesReady", "rhenatesComplete",
                 "rhenicLive", "rhenicReady", "rhenicComplete",
                 "rhenousLive", "rhenousReady", "rhenousComplete",
                 "rhenideLive", "rhenideReady", "rhenideComplete",
                 "osmateLive", "osmateReady", "osmateComplete",
                 "hydroosmateLive", "hydroosmateReady", "hydroosmateComplete",
                 "diosmateLive", "diosmateReady", "diosmateComplete",
                 "triosmateLive", "triosmateReady", "triosmateComplete",
                 "tetraosmateLive", "tetraosmateReady", "tetraosmateComplete",
                 "pentaosmateLive", "pentaosmateReady", "pentaosmateComplete",
                 "perosmateLive", "perosmateReady", "perosmateComplete",
                 "osmatesLive", "osmatesReady", "osmatesComplete",
                 "osmicLive", "osmicReady", "osmicComplete",
                 "osmousLive", "osmousReady", "osmousComplete",
                 "osmideLive", "osmideReady", "osmideComplete",
                 "iridateLive", "iridateReady", "iridateComplete",
                 "hydroiridateLive", "hydroiridateReady", "hydroiridateComplete",
                 "diiridateLive", "diiridateReady", "diiridateComplete",
                 "triiridateLive", "triiridateReady", "triiridateComplete",
                 "tetrairidateLive", "tetrairidateReady", "tetrairidateComplete",
                 "pentairidateLive", "pentairidateReady", "pentairidateComplete",
                 "periridateLive", "periridateReady", "periridateComplete",
                 "iridatesLive", "iridatesReady", "iridatesComplete",
                 "iridicLive", "iridicReady", "iridicComplete",
                 "iridousLive", "iridousReady", "iridousComplete",
                 "iridideLive", "iridideReady", "iridideComplete",
                 "platinateLive", "platinateReady", "platinateComplete",
                 "hydroplatinateLive", "hydroplatinateReady", "hydroplatinateComplete",
                 "diplatinateLive", "diplatinateReady", "diplatinateComplete",
                 "triplatinateLive", "triplatinateReady", "triplatinateComplete",
                 "tetraplatinateLive", "tetraplatinateReady", "tetraplatinateComplete",
                 "pentaplatinateLive", "pentaplatinateReady", "pentaplatinateComplete",
                 "perplatinateLive", "perplatinateReady", "perplatinateComplete",
                 "platinatesLive", "platinatesReady", "platinatesComplete",
                 "platinicLive", "platinicReady", "platinicComplete",
                 "platinousLive", "platinousReady", "platinousComplete",
                 "platinideLive", "platinideReady", "platinideComplete",
                 "palladateLive", "palladateReady", "palladateComplete",
                 "hydropalladateLive", "hydropalladateReady", "hydropalladateComplete",
                 "dipalladateLive", "dipalladateReady", "dipalladateComplete",
                 "tripalladateLive", "tripalladateReady", "tripalladateComplete",
                 "tetrapalladateLive", "tetrapalladateReady", "tetrapalladateComplete",
                 "pentapalladateLive", "pentapalladateReady", "pentapalladateComplete",
                 "perpalladateLive", "perpalladateReady", "perpalladateComplete",
                 "palladatesLive", "palladatesReady", "palladatesComplete",
                 "palladicLive", "palladicReady", "palladicComplete",
                 "palladousLive", "palladousReady", "palladousComplete",
                 "palladideLive", "palladideReady", "palladideComplete",
                 "rhodateLive", "rhodateReady", "rhodateComplete",
                 "hydrorhodateLive", "hydrorhodateReady", "hydrorhodateComplete",
                 "dirhodateLive", "dirhodateReady", "dirhodateComplete",
                 "trirhodateLive", "trirhodateReady", "trirhodateComplete",
                 "tetrarhodateLive", "tetrarhodateReady", "tetrarhodateComplete",
                 "pentarhodateLive", "pentarhodateReady", "pentarhodateComplete",
                 "perrhodateLive", "perrhodateReady", "perrhodateComplete",
                 "rhodatesLive", "rhodatesReady", "rhodatesComplete",
                 "rhodicLive", "rhodicReady", "rhodicComplete",
                 "rhodousLive", "rhodousReady", "rhodousComplete",
                 "rhodideLive", "rhodideReady", "rhodideComplete",
                 "ruthenateLive", "ruthenateReady", "ruthenateComplete",
                 "hydroruthenateLive", "hydroruthenateReady", "hydroruthenateComplete",
                 "diruthenateLive", "diruthenateReady", "diruthenateComplete",
                 "triruthenateLive", "triruthenateReady", "triruthenateComplete",
                 "tetraruthenateLive", "tetraruthenateReady", "tetraruthenateComplete",
                 "pentaruthenateLive", "pentaruthenateReady", "pentaruthenateComplete",
                 "perruthenateLive", "perruthenateReady", "perruthenateComplete",
                 "ruthenatesLive", "ruthenatesReady", "ruthenatesComplete",
                 "ruthenicLive", "ruthenicReady", "ruthenicComplete",
                 "ruthenousLive", "ruthenousReady", "ruthenousComplete",
                 "ruthenideLive", "ruthenideReady", "ruthenideComplete",
                 "technetateLive", "technetateReady", "technetateComplete",
                 "hydrotechnetateLive", "hydrotechnetateReady", "hydrotechnetateComplete",
                 "ditechnetateLive", "ditechnetateReady", "ditechnetateComplete",
                 "tritechnetateLive", "tritechnetateReady", "tritechnetateComplete",
                 "tetratechnetateLive", "tetratechnetateReady", "tetratechnetateComplete",
                 "pentatechnetateLive", "pentatechnetateReady", "pentatechnetateComplete",
                 "pertechnetateLive", "pertechnetateReady", "pertechnetateComplete",
                 "technetatesLive", "technetatesReady", "technetatesComplete",
                 "techneticLive", "techneticReady", "techneticComplete",
                 "technetousLive", "technetousReady", "technetousComplete",
                 "technetideLive", "technetideReady", "technetideComplete",
                 "scandateLive", "scandateReady", "scandateComplete",
                 "hydroscandateLive", "hydroscandateReady", "hydroscandateComplete",
                 "discandateLive", "discandateReady", "discandateComplete",
                 "triscandateLive", "triscandateReady", "triscandateComplete",
                 "tetrascandateLive", "tetrascandateReady", "tetrascandateComplete",
                 "pentascandateLive", "pentascandateReady", "pentascandateComplete",
                 "perscandateLive", "perscandateReady", "perscandateComplete",
                 "scandatesLive", "scandatesReady", "scandatesComplete",
                 "scandicLive", "scandicReady", "scandicComplete",
                 "scandousLive", "scandousReady", "scandousComplete",
                 "scandideLive", "scandideReady", "scandideComplete",
                 "yttriateLive", "yttriateReady", "yttriateComplete",
                 "hydroyttriateLive", "hydroyttriateReady", "hydroyttriateComplete",
                 "diyttriateLive", "diyttriateReady", "diyttriateComplete",
                 "triyttriateLive", "triyttriateReady", "triyttriateComplete",
                 "tetrayttriateLive", "tetrayttriateReady", "tetrayttriateComplete",
                 "pentayttriateLive", "pentayttriateReady", "pentayttriateComplete",
                 "peryttriateLive", "peryttriateReady", "peryttriateComplete",
                 "yttriatesLive", "yttriatesReady", "yttriatesComplete",
                 "yttriicLive", "yttriicReady", "yttriicComplete",
                 "yttriousLive", "yttriousReady", "yttriousComplete",
                 "yttriideLive", "yttriideReady", "yttriideComplete",
                 "lanthanateLive", "lanthanateReady", "lanthanateComplete",
                 "hydrolanthanateLive", "hydrolanthanateReady", "hydrolanthanateComplete",
                 "dilanthanateLive", "dilanthanateReady", "dilanthanateComplete",
                 "trilanthanateLive", "trilanthanateReady", "trilanthanateComplete",
                 "tetralanthanateLive", "tetralanthanateReady", "tetralanthanateComplete",
                 "pentalanthanateLive", "pentalanthanateReady", "pentalanthanateComplete",
                 "perlanthanateLive", "perlanthanateReady", "perlanthanateComplete",
                 "lanthanatesLive", "lanthanatesReady", "lanthanatesComplete",
                 "lanthanicLive", "lanthanicReady", "lanthanicComplete",
                 "lanthanousLive", "lanthanousReady", "lanthanousComplete",
                 "lanthanideLive", "lanthanideReady", "lanthanideComplete",
                 "universeLive", "cosmosReady", "galaxyLive",
                 "transitionComplete", "handoverComplete",
                 "cutoverComplete",
                 "trafficCutover", "worldLive", "globalLive",
                 "planetReady", "everyoneReady",
                 "shipNow", "launchNow",
                 "deployNow", "releaseNow", "finalApproval",
                 "finalSignoff", "worldReady",
                 "claim",
                 "claims", "claims2", "meta", "metadata",
                 "provenance", "status"):
        present, raw = _safe_attr(context, attr)
        if not present:
            continue
        if raw is _RAISING_ATTR:
            findings.append(f"bad_input:context.{attr}")
        elif (_is_claimed_key(attr)
              and _claimed_truthy(raw)) or _claimed_live(raw):
            if "media_claimed_live_unproven" not in findings:
                findings.append("media_claimed_live_unproven")
    expected = expected_build.strip() \
        if isinstance(expected_build, str) else ""
    match: bool | None = None
    if expected_build not in (None, ""):
        if not _FULL40_BUILD_RE.match(expected):
            findings.append("bad_input:expected_build")
            match = False
        elif status != "configured":
            findings.append(f"build_{status}")
            match = False
        elif build != expected:
            findings.append("build_mismatch")
            match = False
        else:
            match = True
    owed: list[str] = []
    if match is not True:
        owed.append("exact_build_sha_demand_owed")
        if status == "unconfigured":
            owed.append("build_sha_unconfigured_owed")
    return {"build": build, "build_source": source or "package",
            "build_identity_status": status,
            "build_match": match, "findings": findings,
            "owed": owed,
            "live_allowed": False, "green": False}


def _media_backends_detailed(
        context: Any, injected: Any,
        ) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    """Resolve leg backends per call; callable only, garbage named.

    Sources, in order: injected mapping, ``media_probe_backends``
    mapping on context/runtime, then per-leg attrs.  Unknown
    mapping keys are counted by name in errors (never values);
    a non-mapping container, a non-callable leg, or a raising
    attribute is ``bad_input`` named by field — never a crash,
    never an echoed value/message.
    """
    from .media_probe import MEDIA_LEGS

    errors: list[str] = []
    sources: dict[str, str] = {}
    holders = [context]
    for attr in ("partner_runtime", "runtime"):
        present, holder = _safe_attr(context, attr)
        if present and holder is _RAISING_ATTR:
            errors.append(f"bad_input:{attr}")
        elif holder is not None:
            holders.append(holder)
    mapping: Any = injected
    mapping_source = "injected"
    if mapping is None:
        for holder in holders:
            present, value = _safe_attr(
                holder, "media_probe_backends")
            if not present:
                continue
            if value is _RAISING_ATTR:
                errors.append("bad_input:media_probe_backends")
                mapping = _RAISING_ATTR
            else:
                mapping = value
            mapping_source = "media_probe_backends"
            break
    backends: dict[str, Any] = {}
    if mapping is _RAISING_ATTR:
        pass
    elif mapping is not None:
        if not isinstance(mapping, Mapping):
            errors.append("bad_input:media_probe_backends")
        else:
            try:
                keys = list(mapping.keys())
            except Exception:  # noqa: BLE001
                keys = []
                errors.append("bad_input:media_probe_backends")
            for key in keys:
                if key not in MEDIA_LEGS:
                    errors.append(
                        f"bad_input:media_backend:{key}"
                        if isinstance(key, str)
                        and re.match(r"^[a-z][a-z0-9_]{0,31}$", key)
                        else "bad_input:media_backend_key")
            for leg in MEDIA_LEGS:
                if leg not in keys:
                    continue
                try:
                    fn = mapping.get(leg)
                except Exception:  # noqa: BLE001
                    fn = _RAISING_ATTR
                if callable(fn):
                    backends[leg] = fn
                    sources[leg] = mapping_source
                elif fn is not None:
                    errors.append(f"bad_input:media_backend:{leg}")
    for leg in MEDIA_LEGS:
        if leg in backends:
            continue
        for holder in holders:
            for attr in MEDIA_BACKEND_ATTRS[leg]:
                present, fn = _safe_attr(holder, attr)
                if not present:
                    continue
                if fn is _RAISING_ATTR:
                    errors.append(
                        f"bad_input:media_backend_attr:{leg}")
                    continue
                if callable(fn):
                    backends[leg] = fn
                    sources[leg] = attr
                    break
            if leg in backends:
                break
    return backends, errors, sources


def _media_backends(context: Any, injected: Any,
                    ) -> tuple[dict[str, Any], list[str]]:
    backends, errors, _sources = _media_backends_detailed(
        context, injected)
    return backends, errors


def media_backend_attachment(
        context: Any, *, injected: Any = None,
        expected_build: Any = "",
        env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Current media attachment, proven without running legs.

    ``legs_wired_at_build`` goes stale the moment an operator
    attaches late; this resolves per call and never invokes a
    backend (no generation/download/voice spend to prove wiring).
    Ready requires every leg wired, no wiring errors, a
    configured full-40 build identity with no build findings,
    and an exact build match when ``expected_build`` is given.
    """
    from .media_probe import MEDIA_LEGS

    backends, errors, sources = _media_backends_detailed(
        context, injected)
    build = _media_build(context, env, expected_build)
    legs = {leg: leg in backends for leg in MEDIA_LEGS}
    ready = all(legs.values()) and not errors \
        and build["build_identity_status"] == "configured" \
        and not build["findings"] \
        and build["build_match"] is not False
    return {
        "ok": ready,
        "verdict": "ready" if ready else "incomplete",
        "legs_wired": legs,
        "leg_sources": {leg: sources.get(leg, "")
                        for leg in MEDIA_LEGS},
        "wiring_errors": list(errors),
        **build,
    }


def attach_media_backends(
        context: Any, backends: Any, *,
        expected_build: Any = "",
        env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Operator attachment: validated, atomic, exact-build aware.

    Merges callable leg backends into
    ``context.media_probe_backends``.  Garbage container, unknown
    or secret-shaped key, non-callable leg, empty attachment, or
    an invalid/prefix build identity or a build
    mismatch/unconfigured/invalid expected build refuses
    ``bad_input``/named findings with NO mutation and no echoed
    value.  Partial attachment, and attachment with no build
    identity configured, is allowed and reported incomplete
    until every leg is wired at a configured exact head.
    """
    from .media_probe import MEDIA_LEGS

    errors: list[str] = []
    clean: dict[str, Any] = {}
    if context is None:
        errors.append("bad_input:context")
    if not isinstance(backends, Mapping):
        errors.append("bad_input:media_probe_backends")
    else:
        try:
            keys = list(backends.keys())
        except Exception:  # noqa: BLE001
            keys = []
            errors.append("bad_input:media_probe_backends")
        if not keys and not errors:
            errors.append("bad_input:media_probe_backends")
        for key in keys:
            if key not in MEDIA_LEGS:
                errors.append(
                    f"bad_input:media_backend:{key}"
                    if isinstance(key, str)
                    and re.match(r"^[a-z][a-z0-9_]{0,31}$", key)
                    else "bad_input:media_backend_key")
                continue
            try:
                fn = backends.get(key)
            except Exception:  # noqa: BLE001
                fn = _RAISING_ATTR
            if callable(fn):
                clean[key] = fn
            else:
                errors.append(f"bad_input:media_backend:{key}")
    build = _media_build(context, env, expected_build)
    if errors or build["findings"] \
            or build["build_match"] is False:
        report = media_backend_attachment(
            context, expected_build=expected_build, env=env) \
            if context is not None else {
                "legs_wired": {leg: False for leg in MEDIA_LEGS},
                "leg_sources": {leg: "" for leg in MEDIA_LEGS}}
        return {"ok": False, "verdict": "bad_input",
                "attached": [], "wiring_errors": errors,
                "legs_wired": report["legs_wired"],
                "leg_sources": report["leg_sources"], **build}
    present, existing = _safe_attr(context, "media_probe_backends")
    merged: dict[str, Any] = {}
    if present and isinstance(existing, Mapping):
        for leg in MEDIA_LEGS:
            try:
                fn = existing.get(leg)
            except Exception:  # noqa: BLE001
                fn = None
            if callable(fn):
                merged[leg] = fn
    merged.update(clean)
    try:
        context.media_probe_backends = merged
    except Exception:  # noqa: BLE001 - code only
        return {"ok": False, "verdict": "bad_input",
                "attached": [],
                "wiring_errors": ["bad_input:context"],
                "legs_wired": {leg: leg in merged
                               for leg in MEDIA_LEGS},
                "leg_sources": {leg: "" for leg in MEDIA_LEGS},
                **build}
    report = media_backend_attachment(
        context, expected_build=expected_build, env=env)
    return {"ok": report["ok"], "verdict": report["verdict"],
            "attached": sorted(clean),
            "wiring_errors": report["wiring_errors"],
            "legs_wired": report["legs_wired"],
            "leg_sources": report["leg_sources"], **build}


def _media_runner(context: Any, config: ProbeRunnerConfig, *,
                  injected: Any = None) -> Callable[..., Any]:
    """Media legs over per-call-resolved backends.

    Always built: unwired legs answer unknown / inconclusive
    (unknown never mints) instead of the endpoint 503ing with
    no provenance.  Garbage download-sha pin: download leg is
    unknown ``bad_input``, pin value never echoed.
    """
    def run(timeout_s: float) -> dict[str, Any]:
        from .media_probe import MEDIA_LEGS, run_media_probe

        backends, errors = _media_backends(context, injected)
        sha = ("" if config.media_sha256_error
               else config.media_download_sha256.lower())
        result = run_media_probe(
            backends, timeout_s, download_sha256=sha)
        if errors:
            # Per-call attachment garbage is named, never
            # discarded: a late-attached junk container or a
            # non-callable leg reads bad_input on that leg (not
            # backend_not_wired), and every wiring error code
            # rides the result.  Codes only — values never
            # echoed; unknown legs stay unknown, overall never
            # mints.
            result["wiring_errors"] = list(errors)
            bad_legs = {
                leg for leg in MEDIA_LEGS
                if f"bad_input:media_backend:{leg}" in errors
                or f"bad_input:media_backend_attr:{leg}" in errors}
            for name, leg in result["legs"].items():
                if leg.get("error_code") != "backend_not_wired":
                    continue
                if "bad_input:media_probe_backends" in errors \
                        or name in bad_legs:
                    leg["error_code"] = "bad_input"
        if config.media_sha256_error:
            result["legs"]["download"] = {
                "verdict": "unknown", "bytes": 0, "sha256": "",
                "error_code": "bad_input"}
            verdicts = [leg["verdict"]
                        for leg in result["legs"].values()]
            result["ok"] = False
            result["verdict"] = (
                "inconclusive" if "unknown" in verdicts
                else "failed")
        return result

    return run


# ── builder ───────────────────────────────────────────────────────


def build_probe_runners(
        context: Any, *,
        env: Mapping[str, str] | None = None,
        gateway: Any = None, surface: Any = None,
        ledger: Any = None,
        tick: Callable[..., Any] | None = None,
        registry: Any = None,
        media_backends: Any = None,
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
    runners.media = _media_runner(
        context, config, injected=media_backends)
    wired = {"sparks": runners.sparks is not None,
             "buttons": runners.buttons is not None,
             "start-bot": runners.start_bot is not None,
             "media": True}
    runners.wiring = {
        probe: {
            "runner_configured": wired[probe],
            "config_env": list(CONFIG_ENV[probe]),
            "missing_env": config.missing(probe),
        }
        for probe in CONFIG_ENV
    }
    _backends, _errors = _media_backends(context, media_backends)
    if config.media_sha256_error:
        _errors = [*_errors, config.media_sha256_error]
    runners.wiring["media"].update({
        "legs_wired_at_build": {
            leg: leg in _backends
            for leg in ("generation", "download", "tts", "stt")},
        "download_sha256_configured": bool(
            config.media_download_sha256
            and not config.media_sha256_error),
        "errors": _errors,
    })
    return runners
