"""Channel heartbeat — claimed channels post on their own clock.

Census defect: ``GroupSurface.channel_cycle`` (queue / series /
digest) worked, but only traffic drove it — a group turn, a
channel sighting, a console tap.  A quiet channel with a due
post waited for an unrelated message.  This module is the
clock: one durable routine job (``__channel_heartbeat_tick__``,
default every 1m, cadence configurable, ``0``/``off`` disables
honestly by retiring the job) driving every CLAIMED channel
with zero traffic required.

Dedupe, layered so tick + turn can never double-post:
- bot-first arbitration exactly like the group-rhythm tick
  (shared claims-ledger marker; an owner-surface runtime
  defers and observes the bot, then falls back when the bot is
  absent);
- the cycle's own 15s gap and advance-only-on-confirmed-send:
  whichever driver posts first removes/advances the entry, the
  other sees it gone.

Transport: WhatsApp newsletter posts ride the adapter's
``channel_send`` verb (the exactly-once stanza-id path) when
available instead of the generic send; polls/forwards are
capability-checked per platform — a poll into a WhatsApp
newsletter fails fast with the reason named, and the cycle's
dead-letter policy (surface by default) moves the queue past
it instead of blocking the head forever.  Dead letters are
surfaced to the owner here (Notifier), once, with copyable
console commands — never silently dropped.
"""
from __future__ import annotations

import contextlib
import time
from typing import Any

from .routine_jobs import (cadence_from_env, ensure_routine_job,
                           parse_cadence, remove_job_by_name)

HEARTBEAT_JOB = "channel heartbeat tick"
HEARTBEAT_SPEC = "every 1m"
HEARTBEAT_TOOL = "__channel_heartbeat_tick__"
CADENCE_ENV = "NM_CHANNEL_HEARTBEAT_CADENCE"

#: Tick-marker bucket width (seconds): two runtimes ticking the
#: same channel inside one bucket arbitrate on the marker.
TICK_BUCKET_S = 60


def ensure_channel_heartbeat_job(
        scheduler: Any, *, spec: Any = None) -> Any:
    """Register the durable channel-heartbeat tick.  Idempotent
    without churn on the main-era scheduler and composing with
    feat/scheduler's ``ensure_job`` (see routine_jobs).
    Cadence: explicit ``spec`` > ``NM_CHANNEL_HEARTBEAT_CADENCE``
    env > ``every 1m``.  ``0``/``off`` retires the job and
    reports the disable honestly.  Best-effort: never raises."""
    if scheduler is None:
        return None
    resolved = (parse_cadence(spec, default=HEARTBEAT_SPEC)
                if spec is not None
                else cadence_from_env(CADENCE_ENV,
                                      default=HEARTBEAT_SPEC))
    if resolved is None:
        removed = remove_job_by_name(scheduler, HEARTBEAT_JOB)
        return {"name": HEARTBEAT_JOB, "status": "disabled",
                "enabled": False, "removed": removed}
    return ensure_routine_job(scheduler, HEARTBEAT_JOB, resolved,
                              HEARTBEAT_TOOL, routine=True)


def _result_ok_info(result: Any) -> tuple[bool, str]:
    if isinstance(result, dict):
        ok = bool(result.get("ok"))
        info = str(result.get("message_id")
                   or result.get("server_id")
                   or result.get("error") or "")
        return ok, info
    ok = bool(getattr(result, "ok", False))
    info = str(getattr(result, "message_id", "")
               or getattr(result, "error", "") or "")
    return ok, info


def channel_transport(gateway: Any, adapter: Any, key: str,
                      surface: Any = None, *,
                      now: float | None = None):
    """Build the ``send(text, entry) -> (ok, info)`` transport
    for one channel — the same split the runtime drive uses
    (polls/forwards ride adapter verbs, media rides
    ``gateway.send_file``), plus the WhatsApp newsletter verb:
    a ``@newsletter`` post goes through ``channel_send`` (the
    exactly-once stanza id) whenever the adapter exposes it,
    never the generic send.  Capability gaps fail the entry
    honestly with the reason named."""
    from ..social.chat.base import ChatKind, ChatRef

    platform = str(key).split(":", 1)[0]
    chat = ChatRef.parse(str(key), kind=ChatKind.CHANNEL)
    is_wa_newsletter = (
        platform.startswith("whatsapp")
        and str(getattr(chat, "chat_id", "")).endswith(
            "@newsletter"))

    def _send(text: str, entry: dict[str, Any]):
        poll = entry.get("poll") or {}
        if poll:
            if is_wa_newsletter:
                return False, (
                    "permanent: WhatsApp channels cannot carry "
                    "polls — the newsletter surface has no poll "
                    "verb")
            fn = getattr(adapter, "send_poll", None) \
                if adapter is not None else None
            if fn is None:
                return False, "this surface cannot post polls"
            try:
                result = fn(
                    chat, str(poll.get("question") or text),
                    [str(o) for o in (poll.get("options") or [])],
                    anonymous=bool(poll.get("anonymous", True)),
                    multiple=bool(poll.get("multiple")),
                    quiz=bool(poll.get("quiz")),
                    correct_option=poll.get("correct"),
                    explanation=str(poll.get("explanation")
                                    or ""))
            except Exception as exc:  # noqa: BLE001
                return False, f"{type(exc).__name__}: {exc}"
            return _result_ok_info(result)
        forward = entry.get("forward") or {}
        if forward:
            if is_wa_newsletter:
                return False, (
                    "permanent: WhatsApp channels cannot "
                    "native-forward posts — no forward verb on "
                    "the newsletter surface")
            fn = getattr(adapter, "forward_post", None) \
                if adapter is not None else None
            if fn is None:
                return False, "this surface cannot forward posts"
            src = ChatRef.parse(
                str(forward.get("from_channel") or ""),
                kind=ChatKind.CHANNEL)
            try:
                result = fn(src, str(
                    forward.get("message_id") or ""), chat)
            except Exception as exc:  # noqa: BLE001
                return False, f"{type(exc).__name__}: {exc}"
            return _result_ok_info(result)
        media = entry.get("media") or {}
        ref = str(media.get("ref") or "")
        if is_wa_newsletter:
            verb = getattr(adapter, "channel_send", None) \
                if adapter is not None else None
            if callable(verb):
                try:
                    if ref and media.get("kind") == "file":
                        result = verb(chat, "",
                                      media_path=ref,
                                      caption=text)
                    else:
                        result = verb(chat, text)
                except Exception as exc:  # noqa: BLE001
                    return False, f"{type(exc).__name__}: {exc}"
                ok, info = _result_ok_info(result)
                if ok and surface is not None:
                    views = (result.get("views")
                             if isinstance(result, dict)
                             else getattr(result, "views", None))
                    if views is not None:
                        with contextlib.suppress(Exception):
                            surface.note_channel_views(
                                key, info, int(views),
                                now=now or time.time())
                return ok, info
            # No verb on this adapter: fall through to the
            # generic gateway send (the pre-heartbeat path) —
            # degraded, never faked as the verb.
        if gateway is None or not callable(
                getattr(gateway, "send", None)):
            return False, "no live gateway for this channel"
        mode = ("HTML" if platform.startswith("telegram")
                and "<" in text else "")
        try:
            if ref and media.get("kind") == "file":
                send_file = getattr(gateway, "send_file", None)
                if send_file is not None:
                    result = send_file(platform, chat, ref,
                                       caption=text)
                else:
                    result = gateway.send(
                        platform, chat, f"{text}\n\n📎 {ref}",
                        parse_mode=mode)
            else:
                result = gateway.send(platform, chat, text,
                                      parse_mode=mode)
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"
        ok, info = _result_ok_info(result)
        if ok and surface is not None:
            views = getattr(result, "views", None)
            if views is not None:
                with contextlib.suppress(Exception):
                    surface.note_channel_views(
                        key, info, int(views),
                        now=now or time.time())
        return ok, info

    return _send


def _surface_dead_letters(surface: Any, key: str,
                          notify: Any,
                          summary: dict[str, Any]) -> None:
    """Surface unsurfaced dead letters to the owner, once.
    With no notifier the letters stay unsurfaced (and listed
    in the summary) for a later tick that can reach the owner
    — surfaced means the owner was actually told."""
    try:
        letters = [row for row in
                   surface.channel_dead_letters(key)
                   if not row.get("surfaced")]
    except Exception:  # noqa: BLE001
        return
    for row in letters:
        summary["dead_letters"].append(
            {"channel": key, "entry": row.get("id"),
             "kind": row.get("kind"),
             "attempts": row.get("attempts"),
             "error": row.get("error")})
        if notify is None:
            continue
        from ..social.chat.typography import cmd

        title = surface.channel_title(key) or key
        body = (
            f"📣 {title}: a queued {row.get('kind') or 'post'} "
            f"could not post after {row.get('attempts')} "
            f"attempt(s) and was moved past so the queue keeps "
            f"flowing. It is kept, not dropped.\n"
            f"• error: {row.get('error')}\n"
            f"• text: {str(row.get('text') or '')[:200]}\n"
            f"Review the queue: {cmd('/console')} then the "
            f"channel's queue section; re-post it from there "
            f"or set {cmd('dead_letter_mode retry_forever')} "
            f"in the channel settings to block-and-retry "
            f"instead.")
        try:
            outcome = notify(
                "channel_dead_letter",
                title=f"Channel post dead-lettered — {title}",
                body=body)
        except Exception:  # noqa: BLE001 - retry next tick
            continue
        if outcome is not False:
            surface.channel_dead_letter_mark_surfaced(
                key, str(row.get("id") or ""))
            summary["surfaced"] += 1


def run_channel_heartbeat_once(
        *, context: Any = None, surface: Any = None,
        workspace_dir: Any = None, now: float | None = None,
        gateway: Any = None, adapters: Any = None,
        send_factory: Any = None, claim: Any = None,
        notify: Any = None, bot_wait_s: float | None = None,
        is_owner_surface: Any = None) -> dict[str, Any]:
    """One heartbeat pass: every claimed channel's cycle runs
    and due posts go out — no message required.  Routine and
    silent; one bad channel never kills the pass.  Unclaimed
    channels hold (the claim is the license)."""
    from .group_rhythm import (BOT_ABSENT_COOLDOWN_S, BOT_WAIT_S,
                               _claim, _claimed_by,
                               _open_claim_ledger, _run_identity,
                               _wait_for_bot_claim)

    now = now if now is not None else time.time()
    if surface is None:
        ws = workspace_dir
        if ws is None and context is not None:
            ws = getattr(getattr(context, "settings", None),
                         "workspace_dir", ".") or "."
        from ..social.chat.group_surface import default_surface

        surface = default_surface(ws or ".")
    if gateway is None and context is not None:
        with contextlib.suppress(Exception):
            from .notifier import resolve_gateway

            gateway = resolve_gateway(context)
    adapters_by_platform = dict(adapters or [])
    if not adapters_by_platform and gateway is not None:
        adapters_by_platform = dict(
            getattr(gateway, "adapters", None) or {})
    if claim is None:
        claim = _open_claim_ledger()
    if notify is None and context is not None:
        with contextlib.suppress(Exception):
            from .notifier import Notifier

            notify = Notifier(context).publish
    registry = None
    ws = workspace_dir
    if ws is None and context is not None:
        ws = getattr(getattr(context, "settings", None),
                     "workspace_dir", ".") or "."
    if ws is not None:
        with contextlib.suppress(Exception):
            from ..social.chat.owner_system import \
                default_registry

            registry = default_registry(ws)
    own, derived_owner = _run_identity(adapters_by_platform,
                                       registry)
    owner_side = (is_owner_surface
                  if isinstance(is_owner_surface, bool)
                  else derived_owner)
    wait_s = BOT_WAIT_S if bot_wait_s is None else bot_wait_s
    summary: dict[str, Any] = {
        "ok": True, "channels": 0, "posted": 0, "held": 0,
        "skipped": 0, "dead_letters": [], "surfaced": 0,
        "failed": []}
    bot_absent_until = 0.0

    for key in surface.channel_keys():
        try:
            if not surface.claim_state(key)["claimed"]:
                summary["held"] += 1
                continue
        except Exception as exc:  # noqa: BLE001
            summary["failed"].append({"channel": key,
                                      "error": str(exc)})
            continue
        platform = str(key).split(":", 1)[0]
        adapter = adapters_by_platform.get(platform)
        if send_factory is None and gateway is None \
                and not callable(getattr(adapter, "channel_send",
                                         None)):
            summary["sender_error"] = (
                "channel heartbeat has no live gateway; due "
                "posts hold for the traffic drive")
            summary["skipped"] += 1
            _surface_dead_letters(surface, key, notify, summary)
            continue
        if adapters is not None and adapter is None \
                and send_factory is None:
            summary["skipped"] += 1
            continue
        if claim is not None:
            bucket = int(now // TICK_BUCKET_S)
            marker = f"system:channel-heartbeat:{key}:{bucket}"
            holder = _claimed_by(claim, marker)
            if holder and holder != own:
                summary["skipped"] += 1
                continue
            if holder == own:
                pass
            elif owner_side and \
                    time.monotonic() < bot_absent_until:
                pass
            elif owner_side:
                if _wait_for_bot_claim(claim, marker, own,
                                       wait_s=wait_s):
                    summary["skipped"] += 1
                    continue
                bot_absent_until = (time.monotonic()
                                    + BOT_ABSENT_COOLDOWN_S)
            if not _claim(claim, marker, own):
                summary["skipped"] += 1
                continue
        try:
            summary["channels"] += 1
            send = (send_factory(key) if send_factory is not None
                    else channel_transport(gateway, adapter, key,
                                           surface, now=now))
            posts = surface.channel_cycle(key, now=now,
                                          send=send)
            summary["posted"] += len(posts)
            _surface_dead_letters(surface, key, notify, summary)
            surface.store.save()
        except Exception as exc:  # noqa: BLE001 - one bad channel
            summary["failed"].append({"channel": key,
                                      "error": str(exc)})
    return summary
