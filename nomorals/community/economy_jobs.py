"""Economy auto-claim + nudge on its own clock.

Census defect: the claim organs worked manual-only — daily
(``GroupSurface.daily_claim``), quests
(``GroupEconomy.claim_quest``), mining
(``GroupEconomy.mining_claim``).  A finished quest sat
unclaimed until its owner happened to tap; a daily streak
broke because nobody reminded the room.  This module is the
registrar + tick, shaped like the group-rhythm clock:

- one durable routine job (``__economy_claim_tick__``, default
  every 15m, cadence configurable, ``0``/``off`` retires it);
- per claimed, economy-on group, per-faucet modes from the
  group's ``economy_claims`` settings (``off`` | ``nudge`` |
  ``auto``; quest defaults auto, daily/mining nudge — all
  configurable per group, read fresh every pass);
- auto-claims ride the organs themselves, so the ledger stays
  the idempotency authority (a second tick pays nobody twice);
- the audience is canonical people, never raw ledger
  identities (``GroupSurface.economy_claimants``): one person
  under two ids is one claimant, bots/Devon herself/system
  accounts/people who left are not claimants at all, and a
  faucet counts only when it is actually claimable for that
  person across all their identities (a daily claimed under
  one id is claimed; a quest completed under one id and
  claimed under another is done);
- personal details — who, which quest, how much, cap blocks
  — go to the person by DM, one aggregated card per person
  per pass with claim buttons matching what it displays.
  The group sees at most ONE concise summary: how many
  members have sparks ready plus the claim commands.  No
  roster, no names, no phone numbers or raw ids in the
  group, ever (the 2026-12-23 screenshot defect).  Wave 63:
  the aggregate is a door/fallback, never an echo — when every
  ready person was reached personally (ephemeral/DM, or the
  same event already delivered on another route) the summary
  is suppressed, so one claim event is one visible actionable
  notice per person across bot/userbot/ephemeral/DM; it posts
  only for people not personally reached (pending start-bot,
  opt-out, DM failure) or a summary-only audience.  A
  DM-shaped store entry is not a group and never ticks (the
  2026-12-24 DM screenshot: personal card + circular aggregate
  both landed in the DM, claim buttons dead there); personal
  claim buttons carry their group scope (``mine in <key>``)
  so they claim from DM/ephemeral exactly as in the group;
- dedupe stamps in the group's extras, keyed by a hashed
  canonical person key: a daily nudge fires once per person
  per day, a quest nudge once per quest period, a mining
  nudge at most every ``nudge_cooldown_s`` (configurable,
  0 = every pass), a cap-blocked notice once per
  person/faucet/day, the group summary at most every
  ``summary_cooldown_s``.  A stamp is written only when its
  message actually went out, so an undelivered DM is
  retried next pass, never consumed silently;
- exactly-once across surfaces (wave 19): when a notification
  ledger is resolved (explicit argument, the surface's
  ``notification_ledger``, or the context database — the same
  ledger the notifier/gateway claim through), every DM event
  (quest/daily/mining auto-receipt, nudge, cap notice) and the
  ONE group summary are claimed in it under canonical ids
  (group chat id with the surface stripped, hashed canonical
  person) BEFORE sending.  An event another surface/process
  already delivered drops out of this pass's aggregated card;
  a failed DM marks its events failed, opening the ledger's
  one failover for the next pass.  No ledger resolved = the
  per-group stamps alone dedupe (single-surface truth, named
  in the truth matrix — never silently claimed as more);
- fanout policy (wave 29, git history): own-account
  surfaces (WhatsApp/userbot) never bulk-DM members by default
  — members who never started the public bot queue pending in
  the shared ledger and the group gets the ONE aggregate plus
  a Start-bot deep-link button; pending cards deliver on bot
  start.  Bot surfaces try ephemeral in-group delivery first,
  then DM, then pending (a can't-initiate refusal is never
  marked failed — failover is how the userbot got copies).
  Cap/opt-out/audit on every fanout; tick election + long
  claim leases stop saturation retries duplicating a pass;
- silent hours hold the whole pass for that group (nothing is
  claimed or nudged into the quiet; the next pass after the
  window does the work — held, never dropped);
- unclaimed groups and economy-off groups are skipped whole;
  every auto-claim and delivered card journals to the group
  audit (counts only on the card line).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
from typing import Any

from ..agents.routine_jobs import (
    cadence_from_env,
    ensure_routine_job,
    parse_cadence,
    remove_job_by_name,
)

ECONOMY_JOB = "economy claim tick"
ECONOMY_SPEC = "every 15m"
ECONOMY_TOOL = "__economy_claim_tick__"
CADENCE_ENV = "NM_ECONOMY_CLAIM_CADENCE"


def _group_scope(key: str) -> str:
    """Canonical group scope for notification identity: the chat
    id with the surface stripped and telegram-family platforms
    folded, so the personal bot, public bot and userbot views
    of ONE room claim the same event, not three copies."""
    platform, _, chat = str(key).partition(":")
    platform = platform.strip().lower()
    if platform.startswith("telegram"):
        platform = "telegram"
    elif platform in ("wa", "whatsapp") or platform.startswith(
            ("wa-", "whatsapp-")):
        platform = "whatsapp"
    return f"{platform}:{chat or key}"

_TICK_THREAD_LOCK = threading.Lock()


def _dedupe_key(key: str, person_key: str, kind: str,
                faucet: str, period: str) -> str:
    """Sparks dedupe identity: chat | member | faucet | day.

    One key shape for every nudge/cap stamp, carrying the
    canonical chat scope (bot/userbot/public views of one room
    fold together), the hashed canonical member, the faucet and
    the day/period bucket.  ``|`` delimiters: chat scope and
    period both contain ``:``."""
    return "|".join((kind, faucet, _group_scope(key),
                     str(person_key), str(period)))


def _legacy_stamp_keys(stamp_key: str) -> list[str]:
    """Pre-wave stamp shapes for the same event, so an upgrade
    or restart never re-sends what the old key already sent."""
    parts = stamp_key.split("|")
    if len(parts) != 5:
        return []
    kind, faucet, _scope, pkey, period = parts
    legacy = [f"{kind}:{faucet}:{pkey}:{period}"]
    if faucet == "mining" and kind == "nudge":
        legacy.append(f"nudge:mining:{pkey}")
    return legacy


@contextlib.contextmanager
def _single_instance_lock(surface: Any):
    """One economy tick at a time, across threads AND processes.

    Tick election in the notification ledger only exists when a
    ledger resolves; two processes (bot + userbot) sharing one
    group store with no ledger both read empty stamps and both
    fan out — the double send.  This lock is unconditional:
    in-process thread lock plus an OS file lock beside the
    group store.  Yields False when another tick holds it; the
    caller then sends nothing (the holder's pass is the pass).
    """
    if not _TICK_THREAD_LOCK.acquire(blocking=False):
        yield False
        return
    handle = None
    locked = True
    try:
        store_path = getattr(
            getattr(surface, "store", None), "path", None)
        if store_path:
            from ..core.filelock import lock_exclusive_nb

            lock_path = os.path.join(
                os.path.dirname(
                    os.path.abspath(str(store_path))),
                ".economy-claim-tick.lock")
            handle = os.fdopen(os.open(lock_path, os.O_CREAT | os.O_RDWR), "a+b")
            locked = lock_exclusive_nb(handle.fileno())
        yield locked
    finally:
        if handle is not None:
            with contextlib.suppress(Exception):
                from ..core.filelock import unlock

                unlock(handle.fileno())
            with contextlib.suppress(Exception):
                handle.close()
        _TICK_THREAD_LOCK.release()


def _disk_stamps(surface: Any, key: str) -> dict[str, Any]:
    """Stamps as persisted on disk for this room (every surface
    entry sharing the chat scope), read fresh under the tick
    lock.  A stale in-memory surface — restarted process, second
    instance loaded before the winner saved — must not re-send
    what disk already records.  Read-only: never reloads the
    store over unsaved in-memory state."""
    store_path = getattr(
        getattr(surface, "store", None), "path", None)
    if not store_path:
        return {}
    try:
        with open(store_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    scope = _group_scope(key)
    merged: dict[str, Any] = {}
    for entry_key, entry in data.items():
        if _group_scope(str(entry_key)) != scope:
            continue
        extras = (entry or {}).get("extras") or {} \
            if isinstance(entry, dict) else {}
        stamps = extras.get("economy_claim_stamps") or {}
        if isinstance(stamps, dict):
            merged.update(stamps)
    return merged



def _event_id(key: str, *parts: Any) -> str:
    return "economy:" + _group_scope(key) + ":" + ":".join(
        str(part) for part in parts)


def _is_dm_shaped_key(key: str, entry: Any = None) -> bool:
    """True when a store key names a DM, not a group.

    The group store also carries DM tenants (a member talking
    to the bot privately materialises an entry); on a bot
    platform such an entry reads "claimed" and economy defaults
    on, so the tick treated the DM as a one-member group: the
    personal card AND the aggregate ("1 member — details in
    your DMs") both landed in that DM.  Shape decides where
    shape can: Telegram DM ids are positive, WhatsApp DM JIDs
    are not group JIDs.  Ambiguous platforms (Discord channel
    vs DM ids share a shape) keep ticking unless the entry
    itself records a DM kind."""
    platform, _, chat = str(key).partition(":")
    platform = platform.strip().lower()
    chat = chat.strip()
    extras = (entry or {}).get("extras") or {} \
        if isinstance(entry, dict) else {}
    kind = str(extras.get("kind") or extras.get("chat_kind")
               or "").strip().lower()
    if kind in ("dm", "private", "direct"):
        return True
    if platform.startswith("telegram") or platform in (
            "tg", "userbot"):
        return chat.isdigit()
    if platform in ("wa", "whatsapp") or platform.startswith(
            ("wa-", "whatsapp-")):
        return not chat.lower().endswith(
            ("@g.us", "@newsletter", "@broadcast"))
    return False


def _scoped(action: str, key: str) -> str:
    """A claim action carrying its group scope token:
    ``mine #<token>`` (typed text lines carry the readable
    ``/mine in <key>`` form; both resolve in the handler,
    which validates membership — a bare ``mine`` in a DM met
    "that's a group command", 2026-12-24 live)."""
    from ..social.chat.notification_ledger import group_scope_token

    return f"{action} {group_scope_token(key)}"


def claim_person_key(platform: str, dm_id: Any) -> str:
    """Stable cross-route person identity for ledger claims:
    a hash of the canonical DM destination (see _claim_person
    in the tick).  Exported so other producers claiming the
    same economy event use the SAME identity."""
    from ..social.chat.notification_ledger import destination_scope

    dest = destination_scope(platform, dm_id)
    return hashlib.sha256(dest.encode()).hexdigest()[:16]


_PHONE_RUN = re.compile(r"\+?\d[\d\s\-.()]{6,}\d")


def _safe_label(label: Any) -> str:
    """A label is decoration: a phone-shaped label becomes
    'member' — raw numbers never ride a DM card or summary.
    Wave 29: paren/dot formats and JID/LID shapes count too
    (the old run regex missed ``+234 (802) …`` / ``0802.222…``,
    which is how a number rode a quoted sparks card)."""
    text = str(label or "member")
    digits = sum(ch.isdigit() for ch in text)
    if "@" in text or digits >= 7:
        return "member"
    return text


_ledger_by_path: dict[str, Any] = {}


def _ledger_at_path(path: str) -> Any:
    ledger = _ledger_by_path.get(path)
    if ledger is None:
        from ..social.chat.notification_ledger import NotificationLedger

        ledger = NotificationLedger(path)
        _ledger_by_path[path] = ledger
    return ledger


def _resolve_ledger(explicit: Any, surface: Any,
                    context: Any) -> Any:
    """The shared exactly-once ledger, or None.

    Order: explicit argument > surface.notification_ledger
    (integrator-bound) > context.db (the notifier's own
    resolution) > ``NM_NOTIFICATION_LEDGER_PATH`` > a ledger
    file beside the group store.

    Wave 29 root cause: the old order ended at context.db, so a
    surface-only pass (or a process whose context carried no db)
    resolved NO ledger and deduped on per-group-entry stamps
    alone — bot + personal + userbot entries for one room each
    sent their own DM + summary copies in the same minute.
    The store-sibling file is shared by every process reading
    that store; deployments splitting surfaces across homes
    point ``NM_NOTIFICATION_LEDGER_PATH`` at one shared file.
    Only a surface with no store path at all resolves None."""
    if explicit is not None:
        return explicit
    bound = getattr(surface, "notification_ledger", None)
    if bound is not None:
        return bound
    db = getattr(context, "db", None) if context is not None \
        else None
    if db is not None:
        with contextlib.suppress(Exception):
            from ..social.chat.notification_ledger import notification_ledger_for

            return notification_ledger_for(db)
    env_path = os.environ.get(
        "NM_NOTIFICATION_LEDGER_PATH", "").strip()
    if env_path:
        with contextlib.suppress(Exception):
            return _ledger_at_path(env_path)
    store_path = getattr(getattr(surface, "store", None),
                         "path", None)
    if store_path:
        with contextlib.suppress(Exception):
            sibling = os.path.join(
                os.path.dirname(os.path.abspath(str(store_path))),
                "notification_ledger.db")
            return _ledger_at_path(sibling)
    return None


def ensure_economy_claim_jobs(scheduler: Any, *,
                              spec: Any = None) -> Any:
    """Register the durable economy-claim tick.  Idempotent
    without churn; composes with feat/scheduler's ensure_job.
    Cadence: explicit > ``NM_ECONOMY_CLAIM_CADENCE`` env >
    ``every 15m``; ``0``/``off`` retires the job honestly."""
    if scheduler is None:
        return None
    resolved = (parse_cadence(spec, default=ECONOMY_SPEC)
                if spec is not None
                else cadence_from_env(CADENCE_ENV,
                                      default=ECONOMY_SPEC))
    if resolved is None:
        removed = remove_job_by_name(scheduler, ECONOMY_JOB)
        return {"name": ECONOMY_JOB, "status": "disabled",
                "enabled": False, "removed": removed}
    return ensure_routine_job(scheduler, ECONOMY_JOB, resolved,
                              ECONOMY_TOOL, routine=True)


def _dedupe_buttons(
        buttons: list[tuple[str, str]],
        home_action: str = "quests",
) -> list[list[tuple[str, str]]]:
    """Identical buttons collapse (many faucets, one daily
    button); Home rides every card; two per row."""
    seen: set[str] = set()
    flat: list[tuple[str, str]] = []
    for label, action in buttons:
        if action not in seen:
            seen.add(action)
            flat.append((label, action))
    if home_action not in seen and "quests" not in seen:
        flat.append(("🏠 Home", home_action))
    return [flat[i:i + 2] for i in range(0, len(flat), 2)]


def _render_person_card(surface: Any, key: str,
                        auto_lines: list[str],
                        nudge_lines: list[str]) -> str:
    """One person's DM card: their faucets, their amounts,
    their claim commands.  This text is personal and is only
    ever sent to that person."""
    from ..social.chat.typography import Card, cmd

    card = Card("economy", title="Sparks waiting", icon="✨")
    if auto_lines:
        card.block_lines(auto_lines, title="Auto-claimed")
    if nudge_lines:
        card.block_lines(nudge_lines, title="Ready to claim")
    card.note(
        "tap a button, or copy a command: "
        + cmd(f"/daily in {key}") + " · "
        + cmd(f"/mine in {key}") + " · "
        + cmd(f"/quests in {key}"))
    from ..social.chat.notification_ledger import redact_phones

    return redact_phones(surface._card_render(key, card))


def _render_summary_card(surface: Any, key: str, *,
                         ready_members: int,
                         auto_count: int, auto_sparks: int,
                         cap_blocked: int,
                         faucets: list[str],
                         pending_members: int = 0) -> str:
    """The whole group-facing surface of a pass: counts and
    claim commands.  No names, no ids, no per-person lines —
    whoever taps a button claims their own sparks."""
    from ..social.chat.typography import Card, cmd

    card = Card("economy", title="Sparks waiting", icon="✨")
    lines: list[str] = []
    if ready_members:
        noun = "member has" if ready_members == 1 \
            else "members have"
        lines.append(
            f"✨ {ready_members} {noun} sparks ready to claim.")
    if auto_count:
        lines.append(
            f"🏅 {auto_count} claim(s) auto-claimed "
            f"(+{auto_sparks} sparks) — receipts by DM.")
    if cap_blocked:
        lines.append(
            f"🧢 {cap_blocked} claim(s) are waiting on the "
            f"earn cap; they stay claimable.")
    commands = {"daily": "/daily", "mining": "/mine",
                "quest": "/quests"}
    shown = [cmd(commands[f]) for f in
             ("daily", "mining", "quest") if f in faucets]
    if shown:
        lines.append("Claim yours here: " + " · ".join(shown)
                     + " — tap a button below.")
    if pending_members:
        # Wave 29: members who never started the bot are NOT
        # bulk-DM'd from the userbot; their card is queued and
        # the Start button below is the door.
        lines.append(
            "📩 Personal cards are queued for "
            f"{pending_members} member(s) — tap Start bot "
            "below and yours lands in your DMs.")
    card.block_lines(lines)
    from ..social.chat.notification_ledger import redact_phones

    return redact_phones(surface._card_render(key, card))



def run_economy_claim_tick_once(
        *, context: Any = None, surface: Any = None,
        workspace_dir: Any = None, now: float | None = None,
        send: Any = None, adapters: Any = None,
        notification_ledger: Any = None,
        only_groups: Any = None) -> dict[str, Any]:
    """Single-instance gate around the economy tick.

    A concurrent tick (retry after thread saturation, bot +
    userbot processes, restart overlap) sends NOTHING and
    reports ``locked`` — the holder's pass is the one pass, and
    its persisted stamps make the next pass a no-op for every
    event it delivered."""
    resolved_surface = surface
    if resolved_surface is None:
        ws = workspace_dir
        if ws is None and context is not None:
            ws = getattr(getattr(context, "settings", None),
                         "workspace_dir", ".") or "."
        from ..social.chat.group_surface import default_surface

        resolved_surface = default_surface(ws or ".")
    with _single_instance_lock(resolved_surface) as acquired:
        if not acquired:
            return {"ok": True, "locked": True, "groups": 0,
                    "auto_claimed": 0, "nudged_groups": 0,
                    "tick_suppressed": 1, "skipped": 1,
                    "failed": []}
        return _run_economy_claim_tick_locked(
            context=context, surface=resolved_surface,
            workspace_dir=workspace_dir, now=now, send=send,
            adapters=adapters,
            notification_ledger=notification_ledger,
            only_groups=only_groups)


def _run_economy_claim_tick_locked(
        *, context: Any = None, surface: Any = None,
        workspace_dir: Any = None, now: float | None = None,
        send: Any = None, adapters: Any = None,
        notification_ledger: Any = None,
        only_groups: Any = None) -> dict[str, Any]:
    """One economy-claim pass over claimed, economy-on groups.

    ``send`` is ``(platform, chat, text, *, buttons,
    parse_mode) -> result`` (the rhythm tick's contract); when
    absent it is built from the context gateway.  With no
    sender the pass still auto-claims (the ledger work needs
    no transport) but nudges hold — a nudge stamp is only
    written when its DM actually went out, so an undelivered
    reminder is retried next pass, never consumed silently.

    ``only_groups`` (wave 32) scopes the pass to exactly those
    group keys — the deployment sparks probe triggers ONE
    designated test group and must never fan a probe pass out
    to every claimed group. Groups outside the scope are not
    touched, claimed, or counted as skipped. ``None`` is the
    routine tick: every claimed, economy-on group.

    NOTE on parallelism: this pass stays serial per group BY
    DESIGN until the group surface is thread-safe — it mutates
    shared surface state (``surface.store`` whole-file save,
    ``_extras``, ``_audit``) with no locking, so fanning groups
    out here would race the store file.  The department lanes
    parallelise every fan-out whose state is per-group; this
    one's blocker is named, not hidden.  The pass outcome still
    teaches department learning (aggregate counts only).
    """
    from ..social.chat.base import ChatRef

    now = now if now is not None else time.time()
    if surface is None:
        ws = workspace_dir
        if ws is None and context is not None:
            ws = getattr(getattr(context, "settings", None),
                         "workspace_dir", ".") or "."
        from ..social.chat.group_surface import default_surface

        surface = default_surface(ws or ".")
    if send is None and context is not None:
        with contextlib.suppress(Exception):
            from ..agents.group_rhythm import _default_sender

            send = _default_sender(context)
    adapters_by_platform = dict(adapters or [])
    summary: dict[str, Any] = {
        "ok": True, "groups": 0, "auto_claimed": 0,
        "auto_sparks": 0, "nudged_groups": 0,
        "dm_nudged": 0, "dm_failed": 0, "dm_suppressed": 0,
        "dm_pending": 0, "dm_ephemeral": 0, "dm_capped": 0,
        "dm_opted_out": 0, "tick_suppressed": 0,
        "summary_suppressed": 0, "dm_skipped": 0,
        "ready_members": 0,
        "cap_blocked": 0, "held": 0,
        "skipped": 0, "failed": []}
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    ledger = _resolve_ledger(notification_ledger, surface,
                             context)
    summary["ledger"] = ledger is not None

    scoped = ({str(k) for k in only_groups}
              if only_groups is not None else None)
    for key in sorted(surface.store.data.keys()):
        if scoped is not None and key not in scoped:
            continue
        try:
            if surface.is_channel(key):
                continue
            if _is_dm_shaped_key(
                    key, surface.store.data.get(key)):
                # A DM tenant is not a group: ticking it sent
                # the personal card + circular aggregate both
                # into the DM (wave 63 live screenshot).
                summary["dm_skipped"] += 1
                continue
            if not surface.claim_state(key)["claimed"]:
                summary["skipped"] += 1
                continue
            if not surface.economy_on(key):
                summary["skipped"] += 1
                continue
        except Exception as exc:  # noqa: BLE001
            summary["failed"].append({"group": key,
                                      "error": str(exc)})
            continue
        platform = str(key).split(":", 1)[0]
        if adapters is not None \
                and adapters_by_platform.get(platform) is None:
            summary["skipped"] += 1
            continue
        if surface.rhythm_silent(key, now=now):
            # Silent hours hold the whole pass: no claims, no
            # nudges into the quiet.  The next pass after the
            # window does the work — held, never dropped.
            summary["held"] += 1
            continue
        # Tick election (wave 29): ONE tick per group at a time,
        # across surfaces/processes sharing the ledger.  Thread
        # saturation (payload bound reached, immune sampler
        # deferred) abandons a slow tick's worker and the retry
        # fires while it still sends — without election both
        # passes read empty stamps and both fan out.  The claim
        # is a lease mutex, released when the pass ends; the
        # per-event claims carry the exactly-once verdicts.
        election = None
        if ledger is not None:
            election = ledger.claim(
                person=f"economy-tick:{_group_scope(key)}",
                event_key="id:tick-election",
                notification_class="economy", surface=platform,
                chat_key=key, lease_seconds=900.0, now=now)
            if not election.claimed:
                summary["tick_suppressed"] += 1
                continue
        try:
            _tick_group(surface, key, platform, now, today,
                        send, summary, ChatRef, ledger=ledger,
                        adapters=adapters_by_platform)
        except Exception as exc:  # noqa: BLE001 - one bad group
            summary["failed"].append({"group": key,
                                      "error": str(exc)})
        finally:
            if election is not None and ledger is not None:
                ledger.release_claim(election)
    try:
        from .department import record_community_outcome

        record_community_outcome(
            "economy_claim_tick", not summary["failed"],
            detail=f"groups={summary['groups']} "
                   f"auto_claimed={summary['auto_claimed']} "
                   f"nudged={summary['nudged_groups']} "
                   f"dm={summary['dm_nudged']} "
                   f"ready={summary['ready_members']} "
                   f"held={summary['held']} "
                   f"failed={len(summary['failed'])}",
            status=None if not summary["failed"] else "errored")
    except Exception:  # noqa: BLE001 - learning never breaks a tick
        pass
    return summary


def _tick_group(surface: Any, key: str, platform: str,
                now: float, today: str, send: Any,
                summary: dict[str, Any], chat_ref: Any,
                ledger: Any = None,
                adapters: Any = None) -> None:
    from ..community.group_economy import QUESTS
    from ..social.chat.typography import cmd

    cfg = surface.economy_claim_cfg(key)
    econ = surface.economy
    extras = surface._extras(key)
    stamps: dict[str, Any] = dict(
        extras.get("economy_claim_stamps") or {})
    # Restart / stale-instance truth: disk stamps for this room
    # (any surface entry) win over a stale in-memory copy.
    stamps.update(_disk_stamps(surface, key))
    summary["groups"] += 1
    audience = cfg.get("audience") or "dm+summary"
    want_dm = "dm" in audience
    want_summary = "summary" in audience
    announce_auto = bool(cfg.get("announce_auto", True))

    # Per-person outcomes for this pass.
    people_out: list[dict[str, Any]] = []
    ready_members = 0
    ready_faucets: set[str] = set()
    auto_count = 0
    auto_sparks = 0
    cap_count = 0
    new_activity = False

    for person in surface.economy_claimants(key):
        pkey = person["person_key"]
        label = _safe_label(person["label"])
        # Defence in depth behind economy_claimants (which
        # already excludes bot/self/system/left): a DM target
        # that is group-shaped is never a person — personal
        # economy details do not land in a group, ever.
        from ..social.chat.notification_ledger import is_group_chat_id

        if is_group_chat_id(person.get("dm_id")):
            continue
        rep = person["user_id"]
        ids = list(person["ids"])
        auto_lines: list[str] = []
        auto_events: list[str] = []
        mining_event = ""
        nudge_lines: list[str] = []
        buttons: list[tuple[str, str]] = []
        pending: dict[str, Any] = {}
        person_ready = False

        def _stamped(stamp_key: str, _pending: Any = pending) -> bool:
            if stamp_key in stamps or stamp_key in _pending:
                return True
            return any(legacy in stamps or legacy in _pending
                       for legacy in _legacy_stamp_keys(
                           stamp_key))

        def _stamp(stamp_key: str) -> None:
            pending[stamp_key] = now

        # ── quests ──────────────────────────────────────
        if cfg["quest"] != "off":
            # Judge each quest across every identity: complete
            # anywhere counts, claimed anywhere is done, and
            # the claim executes under the identity holding
            # the progress.
            quests: dict[str, dict[str, Any]] = {}
            for uid in ids:
                for quest_id, quest in econ.quest_progress(
                        key, uid, now).items():
                    row = quests.setdefault(quest_id, {
                        "quest": quest, "holder": uid,
                        "complete": False, "claimed": False,
                        "locked": True})
                    if quest.get("claimed"):
                        row["claimed"] = True
                    if quest.get("complete") \
                            and not quest.get("locked"):
                        row["complete"] = True
                        row["locked"] = False
                        row["holder"] = uid
                        row["quest"] = quest
            for quest_id in sorted(quests):
                row = quests[quest_id]
                quest = row["quest"]
                if not row["complete"] or row["claimed"]:
                    # Incomplete, already claimed, or a locked
                    # welcome-chain step (earlier steps first):
                    # not claimable, not cap-blocked, not
                    # counted.
                    continue
                person_ready = True
                ready_faucets.add("quest")
                holder = row["holder"]
                # The member-aware bucket: calendar for
                # daily/weekly, the member's join epoch for
                # welcome — the same bucket claim_quest records
                # the claim under.
                period = econ._quest_period_key(
                    key, holder, QUESTS[quest_id]["period"], now)
                if cfg["quest"] == "auto":
                    if not econ.is_verified(key, holder):
                        econ.verify_member(key, holder)
                    entry = econ.claim_quest(
                        key, holder, quest_id, now=now)
                    if entry is not None:
                        summary["auto_claimed"] += 1
                        summary["auto_sparks"] += int(entry.amount)
                        auto_count += 1
                        auto_sparks += int(entry.amount)
                        surface._audit(
                            key, "economy_auto_claim",
                            user_id=holder, faucet="quest",
                            quest=quest_id,
                            amount=int(entry.amount))
                        if announce_auto:
                            auto_lines.append(
                                f"🏅 {label} — quest "
                                f"**{quest['name']}** "
                                f"+{int(entry.amount)} sparks")
                            auto_events.append(_event_id(
                                key, "quest", quest_id, period,
                                "claimed", entry.id or ""))
                            new_activity = True
                        continue
                    # Complete but unpayable: the group's earn
                    # cap is the blocker (verified above, not
                    # yet claimed).  Surface it to the person,
                    # deduped.
                    summary["cap_blocked"] += 1
                    cap_count += 1
                    stamp_key = _dedupe_key(
                        key, pkey, "cap", "quest",
                        f"{quest_id}:{period}")
                    if not _stamped(stamp_key):
                        _stamp(stamp_key)
                        nudge_lines.append(
                            f"🧢 {label} — quest "
                            f"**{quest['name']}** is complete "
                            f"but the earn cap blocks the "
                            f"payout; it stays claimable: "
                            + cmd(f"/quests claim {quest_id} in {key}"))
                        buttons.append((
                            f"🏅 Claim {quest['name']}",
                            _scoped(
                                f"quests claim {quest_id}",
                                key)))
                        new_activity = True
                else:  # nudge
                    stamp_key = _dedupe_key(
                        key, pkey, "nudge", "quest",
                        f"{quest_id}:{period}")
                    if _stamped(stamp_key):
                        continue
                    _stamp(stamp_key)
                    nudge_lines.append(
                        f"🏅 {label} — quest "
                        f"**{quest['name']}** complete "
                        f"(+{int(quest['reward'])}): "
                        + cmd(f"/quests claim {quest_id} in {key}"))
                    buttons.append((
                        f"🏅 Claim {quest['name']}",
                        _scoped(f"quests claim {quest_id}",
                                key)))
                    new_activity = True
        # ── daily ───────────────────────────────────────
        if cfg["daily"] != "off":
            statuses = [surface.daily_status(key, uid, now=now)
                        for uid in ids]
            if not any(s["claimed_today"] for s in statuses):
                person_ready = True
                ready_faucets.add("daily")
                if cfg["daily"] == "auto":
                    result = surface.daily_claim(key, rep,
                                                 now=now)
                    if result.get("ok"):
                        summary["auto_claimed"] += 1
                        summary["auto_sparks"] += int(
                            result["amount"])
                        auto_count += 1
                        auto_sparks += int(result["amount"])
                        surface._audit(
                            key, "economy_auto_claim",
                            user_id=rep, faucet="daily",
                            amount=int(result["amount"]))
                        if announce_auto:
                            auto_lines.append(
                                f"🌅 {label} — daily "
                                f"+{int(result['amount'])} "
                                f"sparks (streak "
                                f"{int(result['streak'])})")
                            auto_events.append(_event_id(
                                key, "daily", today, "claimed"))
                            new_activity = True
                    elif result.get("reason") == "cap":
                        summary["cap_blocked"] += 1
                        cap_count += 1
                        stamp_key = _dedupe_key(key, pkey, "cap",
                                            "daily", today)
                        if not _stamped(stamp_key):
                            _stamp(stamp_key)
                            nudge_lines.append(
                                f"🧢 {label} — daily is ready "
                                f"but the earn cap blocks it; "
                                f"claim when it lifts: "
                                + cmd(f"/daily in {key}"))
                            buttons.append((
                                "🌅 Claim daily",
                                _scoped("daily", key)))
                            new_activity = True
                else:
                    stamp_key = _dedupe_key(key, pkey, "nudge",
                                            "daily", today)
                    if not _stamped(stamp_key):
                        _stamp(stamp_key)
                        streak = max(
                            int(s["streak"] or 0)
                            for s in statuses)
                        nudge_lines.append(
                            f"🌅 {label} — daily unclaimed"
                            + (f" (streak {streak} at risk)"
                               if streak else "")
                            + ": " + cmd(f"/daily in {key}"))
                        buttons.append((
                            "🌅 Claim daily",
                            _scoped("daily", key)))
                        new_activity = True
        # ── mining ──────────────────────────────────────
        if cfg["mining"] != "off":
            mstatuses = [econ.mining_status(key, uid, now=now)
                         for uid in ids]
            # Ready for the person only when every identity is
            # off cooldown: a claim under one id starts the
            # person's cooldown, it does not leave a second
            # claim waiting under the other.
            if all(m["ready"] for m in mstatuses):
                person_ready = True
                ready_faucets.add("mining")
                # Wave 63: the mining claim event is this ready
                # period (keyed by the last claim), not an
                # epoch-aligned cooldown bucket — bot at 11:59
                # and userbot at 12:00 minted two events for one
                # ready period at every bucket boundary.  A new
                # claim starts a new period = a distinct event.
                mining_event = _event_id(
                    key, "nudge", "mining",
                    int(max(float(m.get("last_claim") or 0)
                            for m in mstatuses)))
                rate = max(int(m["rate"]) for m in mstatuses)
                if cfg["mining"] == "auto":
                    if not econ.is_verified(key, rep):
                        econ.verify_member(key, rep)
                    entry = econ.mining_claim(key, rep, now=now)
                    if entry is not None:
                        summary["auto_claimed"] += 1
                        summary["auto_sparks"] += int(entry.amount)
                        auto_count += 1
                        auto_sparks += int(entry.amount)
                        surface._audit(
                            key, "economy_auto_claim",
                            user_id=rep, faucet="mining",
                            amount=int(entry.amount))
                        if announce_auto:
                            auto_lines.append(
                                f"⛏️ {label} — mining "
                                f"+{int(entry.amount)} sparks")
                            auto_events.append(_event_id(
                                key, "mining", "claimed",
                                entry.id or today))
                            new_activity = True
                    else:
                        summary["cap_blocked"] += 1
                        cap_count += 1
                        stamp_key = _dedupe_key(key, pkey, "cap",
                                            "mining", today)
                        if not _stamped(stamp_key):
                            _stamp(stamp_key)
                            nudge_lines.append(
                                f"🧢 {label} — mining is ready "
                                f"but the earn cap blocks it: "
                                + cmd(f"/mine in {key}"))
                            buttons.append(("⛏️ Mine", _scoped("mine", key)))
                            new_activity = True
                else:
                    cooldown = float(
                        cfg.get("nudge_cooldown_s") or 0)
                    stamp_key = _dedupe_key(
                        key, pkey, "nudge", "mining", today)
                    last = max(
                        [float(stamps.get(k) or 0)
                         for k in [stamp_key]
                         + _legacy_stamp_keys(stamp_key)]
                        or [0.0])
                    if cooldown and now - last < cooldown:
                        pass
                    elif stamp_key in pending:
                        pass
                    else:
                        _stamp(stamp_key)
                        nudge_lines.append(
                            f"⛏️ {label} — mining ready "
                            f"(+{rate}): " + cmd(f"/mine in {key}"))
                        buttons.append(("⛏️ Mine", _scoped("mine", key)))
                        new_activity = True

        if person_ready:
            ready_members += 1
        if auto_lines or nudge_lines:
            people_out.append({
                "person": person, "auto_lines": auto_lines,
                "auto_events": auto_events,
                "mining_event": mining_event,
                "nudge_lines": nudge_lines, "buttons": buttons,
                "pending": pending})

    summary["ready_members"] += ready_members
    if not people_out:
        # Nothing to say.  Stamps only ever ride a delivered
        # message, so a quiet pass writes nothing.
        surface.store.save()
        return
    if send is None:
        # Auto-claims already landed in the ledger (audited);
        # the DMs, the summary — and their stamps — hold for a
        # pass with a live sender.
        summary["sender_error"] = (
            "economy claim tick has no live sender; nudges "
            "hold for the next pass")
        surface.store.save()
        return

    def _deliver(chat: Any, text: str,
                 button_rows: list,
                 event_id: str = "") -> tuple[bool, str, bool, str]:
        """``(ok, error, in_flight, verdict)`` — ``in_flight`` (wave 81)
        is a delivery-unknown or adapter-queued outcome: the
        card may already be live or sits in the adapter outbox
        for its one delivery, so claims stay in flight (never
        mark_failed/release/pending, which would open a second
        copy) and the person is not counted uncovered."""
        mode = ("HTML" if platform.startswith("telegram")
                and "<" in text else "")
        try:
            try:
                # Wave 29: mark the send as our system
                # notification so the gateway outbound guard
                # fingerprints it and inbound echoes are
                # recognised.  The old bare send carried no
                # marker at all.
                # Wave 86 (breaker F6/F16): canonical event id
                # rides to the gateway (identity, not rendered-
                # text fingerprint), and the per-group opt-in
                # is named explicitly for the gateway start-gate.
                result = send(
                    platform, chat, text, buttons=button_rows,
                    parse_mode=mode, system_notification=True,
                    notification_event_id=event_id,
                    notification_class="sparks",
                    allow_own_account_dm=bool(
                        cfg.get("allow_userbot_dm")))
            except TypeError:
                try:
                    result = send(
                        platform, chat, text,
                        buttons=button_rows, parse_mode=mode,
                        system_notification=True,
                        notification_event_id=event_id,
                        notification_class="sparks")
                except TypeError:
                    result = send(platform, chat, text,
                                  buttons=button_rows,
                                  parse_mode=mode)
        except Exception as exc:  # noqa: BLE001 - one bad DM
            _unknown = bool(
                getattr(exc, "delivery_unknown", False)
                or getattr(exc, "queued", False))
            return False, str(exc), _unknown, (
                "delivery_unknown" if _unknown else "failed_unknown")
        if isinstance(result, bool):
            return (result, "" if result else "send failed", False,
                    "delivered" if result else "failed_unknown")
        verdict = str(getattr(result, "verdict", "") or "").lower()
        _known = {
            "delivered", "already_delivered", "in_flight",
            "delivery_unknown", "delivery_unknown_escalated",
            "queued", "queued_escalated", "exhausted",
            "failed_terminal", "failed_transient", "failed_unknown",
            "skipped", "dry_run", "refused", "partial"}
        if verdict and verdict not in _known:
            verdict = "delivery_unknown"  # garbage fails closed
        ok = bool(getattr(result, "ok", False)) and verdict in (
            "", "delivered")
        return ok, str(getattr(result, "error", "") or ""), bool(
            not ok and (getattr(result, "delivery_unknown", False)
                        or getattr(result, "queued", False)
                        or verdict in (
                            "in_flight", "delivery_unknown",
                            "delivery_unknown_escalated", "queued",
                            "queued_escalated"))), verdict

    delivered_stamps: dict[str, Any] = {}

    def _commit_stamps() -> None:
        """Persist delivered stamps NOW, not at pass end.

        Restart/crash after a DM landed but before the final
        save re-sent the whole card (stamps lived only in
        memory).  Every delivery commits its dedupe stamps to
        disk before the next send."""
        if not delivered_stamps:
            return
        stamps.update(delivered_stamps)
        cutoff = now - 40 * 86400
        pruned = {k: v for k, v in stamps.items()
                  if float(v or 0) >= cutoff}
        stamps.clear()
        stamps.update(pruned)
        extras["economy_claim_stamps"] = dict(stamps)
        delivered_stamps.clear()
        surface.store.save()

    dm_delivered = 0
    dm_attempts = 0
    pending_members = 0
    # Wave 63 coverage: the aggregate posts only for people NOT
    # personally reached.  ``uncovered`` counts pending/opt-out/
    # failed people; ``summary_event_ids`` is the single delivery
    # identity of the aggregate — the underlying claim events,
    # never volatile counts (bot auto-claimed quests, the
    # userbot pass then rendered different counts and minted a
    # second aggregate for the same events, live triple).
    uncovered_members = 0
    uncovered_auto = 0
    summary_event_ids: list[str] = []
    personal_destinations: set[str] = set()

    def _nudge_event(stamp_key: str, out: Any = None) -> str:
        """Canonical event id for one nudge/cap stamp: the stamp
        minus the person segment (the ledger person scope
        carries identity).  Mining uses the ready-period event
        recorded on the person row (wave 63, no bucket
        boundary); other faucets are period-stamped already."""
        if out is not None and out.get("mining_event") and (
                stamp_key.startswith(
                    ("nudge:mining:", "cap:mining:",
                     "nudge|mining|", "cap|mining|"))):
            return str(out["mining_event"])
        if "|" in stamp_key:
            kind, faucet, _scope, _pkey, period = (
                stamp_key.split("|", 4) + [""] * 5)[:5]
            return _event_id(key, kind, faucet, period)
        parts = stamp_key.split(":")
        if len(parts) >= 3:
            parts = parts[:2] + parts[3:]
        return _event_id(key, *parts)

    def _claim_person(person: dict[str, Any]) -> str:
        """Stable cross-route person identity for ledger claims:
        a hash of the canonical DM destination.  ``person_key``
        hashes identity signals (username vs id vs phone) that
        differ between the bot and userbot views of one room, so
        the same person's event claimed under two person scopes
        and delivered twice; the DM destination is the same on
        every route.  Hashed — no raw id/phone in the ledger."""
        return claim_person_key(platform, person["dm_id"])

    def _claim(person: dict[str, Any], event_id: str) -> Any:
        """Claim one DM event in the shared ledger (None when
        no ledger resolved — stamp-only dedupe)."""
        if ledger is None:
            return None
        return ledger.claim(
            person=(f"economy:{_group_scope(key)}:"
                    f"{_claim_person(person)}"),
            event_key=f"id:{event_id}",
            notification_class=("mining" if ":mining:" in event_id
                                else "sparks"),
            surface=platform, chat_key=str(person["dm_id"]),
            # Long lease: a bulk pass queued in gateway lanes
            # must not be taken over as "dead" at 120s and
            # delivered twice (thread-saturation duplicate).
            lease_seconds=900.0, now=now)

    if want_dm:
        for out in people_out:
            person = out["person"]
            stamp_keys = list(out["pending"].keys())
            # Claim every event in the aggregated card BEFORE
            # sending: an event another surface/process already
            # delivered drops out of the card (its stamp commits
            # — delivered is delivered), the rest ride ONE DM.
            claims: list[Any] = []
            auto_keep: list[str] = []
            # Per-event lines ride the pending queue (wave-56
            # audit D6): if some events are delivered elsewhere
            # before the member starts the bot, delivery renders
            # ONLY the undelivered lines + their buttons instead
            # of re-sending the whole aggregate card.
            event_lines: list[dict[str, Any]] = [{
                "event_key": "", "line": "✨ **Sparks waiting**"}]
            for line, event_id in zip(
                    out["auto_lines"],
                    out.get("auto_events") or
                    [""] * len(out["auto_lines"])):
                claim = _claim(person, event_id) if event_id \
                    else None
                if claim is not None and not claim.claimed:
                    summary["dm_suppressed"] += 1
                    continue
                if claim is not None:
                    claims.append(claim)
                auto_keep.append(line)
                event_lines.append({
                    "event_key": claim.event_key if claim else "",
                    "line": line, "section": "Auto-claimed",
                    "buttons": []})
            nudge_keep: list[str] = []
            buttons_keep: list[tuple[str, str]] = []
            for i, line in enumerate(out["nudge_lines"]):
                stamp_key = (stamp_keys[i]
                             if i < len(stamp_keys) else "")
                claim = _claim(person, _nudge_event(stamp_key, out)) \
                    if stamp_key else None
                if claim is not None and not claim.claimed:
                    summary["dm_suppressed"] += 1
                    # Breaker F7: only already_delivered commits
                    # the stamp; in-flight/unknown/exhausted
                    # winners may still fail, and a committed
                    # stamp would mute the re-nudge forever.
                    if stamp_key and claim.reason \
                            == "already_delivered":
                        delivered_stamps[stamp_key] = \
                            out["pending"][stamp_key]
                        _commit_stamps()
                    continue
                if claim is not None:
                    claims.append(claim)
                nudge_keep.append(line)
                button = (out["buttons"][i]
                          if i < len(out["buttons"]) else None)
                if button is not None:
                    buttons_keep.append(button)
                event_lines.append({
                    "event_key": claim.event_key if claim else "",
                    "line": line, "section": "Ready to claim",
                    "buttons": [button] if button else []})
            event_lines.append({
                "event_key": "",
                "line": ("tap a button, or copy a command: "
                         f"`/daily in {key}` · "
                         f"`/mine in {key}` · "
                         f"`/quests in {key}`"),
                "buttons": [("🏠 Home", _scoped("quests", key))]})
            summary_event_ids.extend(
                f"{_claim_person(person)}:{eid}" for eid in (
                    list(out.get("auto_events") or []) + [
                        _nudge_event(sk, out)
                        for sk in stamp_keys]))
            if not auto_keep and not nudge_keep:
                # Every event already delivered once on another
                # route: covered — no personal copy, and this
                # person does not make the aggregate post.
                continue
            text = _render_person_card(
                surface, key, auto_keep, nudge_keep)
            button_rows = _dedupe_buttons(
                buttons_keep, home_action=_scoped("quests", key))
            event_keys = [
                c.event_key for c in claims if c is not None]
            from ..social.chat.notification_ledger import is_bot_surface, is_own_account_surface

            def _queue_pending(reason: str) -> bool:
                """Queue the personal card for start-the-bot
                delivery; stamps commit (the queue IS the
                delivery vehicle) and event claims release so
                the bot-start delivery can claim them then.
                Never a userbot fallback."""
                nonlocal pending_members
                if ledger is None:
                    return False
                pid = ledger.queue_pending(
                    # claim identity, so bot-start delivery claims
                    # the same (person,event) this pass claimed
                    person_key=_claim_person(person),
                    dm_id=str(person["dm_id"]),
                    group_scope=_group_scope(key),
                    event_keys=event_keys, text=text,
                    buttons=button_rows, event_lines=event_lines,
                    now=now)
                if not pid:
                    return False
                summary["dm_pending"] += 1
                pending_members += 1
                delivered_stamps.update(out["pending"])
                _commit_stamps()
                for claim in claims:
                    ledger.release_claim(claim)
                surface._audit(
                    key, "economy_dm_pending",
                    person=person["person_key"], reason=reason,
                    surface=platform)
                return True

            def _delivered(basis: str) -> None:
                nonlocal dm_delivered
                dm_delivered += 1
                summary["dm_nudged"] += 1
                delivered_stamps.update(out["pending"])
                _commit_stamps()
                from ..social.chat.notification_ledger import destination_scope

                personal_destinations.add(destination_scope(
                    platform, person["dm_id"]))
                for claim in claims:
                    ledger.mark_delivered(
                        claim, surface=basis, now=now)

            def _uncovered() -> None:
                nonlocal uncovered_members, uncovered_auto
                uncovered_members += 1
                uncovered_auto += len(auto_keep)

            # Opt-out is absolute: no personal card on any
            # surface, no pending queue.  Group aggregate only.
            opt_out = {str(v) for v in
                       cfg.get("dm_opt_out_ids") or []}
            member = person.get("member") or {}
            if (opt_out & {str(person["dm_id"]),
                           str(person["person_key"]),
                           *[str(i) for i in person["ids"]]}) \
                    or member.get("dm_opt_out") \
                    or member.get("sparks_dm_opt_out"):
                summary["dm_opted_out"] += 1
                _uncovered()
                delivered_stamps.update(out["pending"])
                _commit_stamps()
                for claim in claims:
                    ledger.mark_delivered(
                        claim, surface="opt-out", now=now)
                continue
            # Bulk cap: bounded work per pass; the rest queue
            # pending instead of occupying a payload thread
            # until abandonment + retry duplicates them.
            if dm_attempts >= int(cfg.get("dm_max_per_pass")
                                  or 30):
                summary["dm_capped"] += 1
                _uncovered()
                if not _queue_pending("dm-cap"):
                    for claim in claims:
                        ledger.release_claim(claim)
                continue
            # Own-account surface (WhatsApp / userbot): NEVER
            # bulk-DM by default.  Members who never started
            # the public bot queue pending; the group aggregate
            # + Start button is the door.  Explicit per-group
            # opt-in is the only way back, under the cap+audit.
            if is_own_account_surface(platform) \
                    and not cfg.get("allow_userbot_dm"):
                _uncovered()
                if not _queue_pending("userbot-no-opt-in"):
                    for claim in claims:
                        ledger.release_claim(claim)
                continue
            dm_attempts += 1
            # Legit private route for unstarted members on a
            # bot surface: ephemeral in-group delivery (admin
            # bot may reach any non-bot member privately inside
            # the group; no start, no userbot, no MTProto
            # initiation bypass — see git history).
            adapter = (adapters or {}).get(platform) \
                if isinstance(adapters, dict) else None
            ephemeral = getattr(adapter, "send_ephemeral", None)
            if cfg.get("ephemeral_dm") \
                    and is_bot_surface(platform) \
                    and callable(ephemeral):
                # Wave 63 live: the ephemeral card rendered raw
                # HTML tags — it was sent with no parse_mode and
                # no buttons.  Thread both; an adapter that
                # cannot take them gets tag-stripped text plus
                # tappable action lines, never raw markup.
                eparse = ("HTML" if platform.startswith(
                    "telegram") and "<" in text else "")
                try:
                    eres = ephemeral(
                        chat_ref.parse(key, kind="group"),
                        str(person["dm_id"]), text,
                        parse_mode=eparse, buttons=button_rows)
                except TypeError:
                    from ..social.chat.platforms import strip_html
                    from ..social.chat.tgbot_buttons import append_action_lines

                    try:
                        eres = ephemeral(
                            chat_ref.parse(key, kind="group"),
                            str(person["dm_id"]),
                            append_action_lines(
                                strip_html(text), button_rows,
                                platform))
                    except Exception as exc:  # noqa: BLE001
                        eres = exc
                except Exception as exc:  # noqa: BLE001
                    eres = exc
                eok = eres if isinstance(eres, bool) else bool(
                    isinstance(eres, dict) and eres.get("ok"))
                if eok:
                    summary["dm_ephemeral"] += 1
                    _delivered(f"{platform}-ephemeral")
                    continue
                from ..social.chat.notification_ledger import ephemeral_outcome_unknown

                if ephemeral_outcome_unknown(eres):
                    # Wave 81/86 (breaker F8): ephemeral dispatch
                    # may be live / queued once — including a
                    # lost ack flattened to ok=False+timeout with
                    # no flag. Falling through to DM would
                    # duplicate it. Claims stay in flight; mark
                    # them unknown so reconciliation/escalation
                    # owns the verdict, not lease takeover.
                    for claim in claims:
                        if ledger is not None:
                            ledger.mark_delivery_unknown(
                                claim,
                                error="ephemeral delivery "
                                      "unknown",
                                now=now)
                    summary["dm_in_flight"] = \
                        summary.get("dm_in_flight", 0) + 1
                    continue
                # Clean terminal refusal (not admin / 400):
                # Telegram provably did not accept it — fall
                # through to DM (started members), then pending.
            chat = chat_ref(
                platform=platform, chat_id=person["dm_id"],
                kind="dm", peer=person["dm_id"])
            ok, error, in_flight, verdict = _deliver(
                chat, text, button_rows,
                event_id="sparks-card:{}:{}:{}".format(
                    _group_scope(key), _claim_person(person),
                    hashlib.sha256(
                        "|".join(sorted(event_keys)).encode()
                    ).hexdigest()[:16]))
            if ok:
                _delivered(platform)
            elif verdict == "already_delivered":
                # Covered by the winner: stamps commit, claims
                # retire suppressed, never uncovered/aggregate,
                # never counted as a fresh DM.
                summary["dm_suppressed"] += 1
                delivered_stamps.update(out["pending"])
                _commit_stamps()
                from ..social.chat.notification_ledger import destination_scope as _ds

                personal_destinations.add(_ds(
                    platform, person["dm_id"]))
                for claim in claims:
                    _ms = getattr(ledger, "mark_suppressed", None)
                    if callable(_ms):
                        _ms(claim, surface=platform, now=now)
                    elif ledger is not None:
                        ledger.mark_delivered(
                            claim, surface="already-delivered",
                            now=now)
            elif verdict in ("skipped", "dry_run", "refused",
                             "partial"):
                summary["dm_suppressed"] += 1
                for claim in claims:
                    if ledger is not None:
                        ledger.release_claim(claim)
            elif in_flight:
                # Wave 81: leave every claim in flight — no
                # mark_failed (failover copy), no release
                # (re-claim copy), no pending queue, and not
                # uncovered (the aggregate would duplicate a
                # card that may already be live / queued once).
                summary["dm_in_flight"] = \
                    summary.get("dm_in_flight", 0) + 1
            elif any(marker in error.lower() for marker in (
                    "can't initiate", "cant initiate",
                    "initiate conversation",
                    "can't send messages", "cant send messages",
                    "chat not found", "bot was blocked",
                    "blocked by user", "forbidden",
                    "chat_write_forbidden",
                    "peer_id_invalid", "user is deactivated",
                    "start-gate:")):
                # Never started / blocked: queue pending, do
                # NOT mark failed — a failover mark is exactly
                # how the userbot surface got the copy.
                _uncovered()
                if not _queue_pending("bot-not-started"):
                    for claim in claims:
                        ledger.release_claim(claim)
            else:
                summary["dm_failed"] += 1
                _uncovered()
                # Real failure: mark each event failed, opening
                # the ledger's ONE failover (next pass/surface);
                # stamps stay uncommitted so the retry is real.
                for claim in claims:
                    ledger.mark_failed(
                        claim, error="economy DM failed",
                        now=now)

    summary_sent = False
    # Wave 63: aggregate = door/fallback only.  Everyone reached
    # personally (or already delivered on another route) means
    # the summary would be a second visible notice for the same
    # claim events — suppress it.  It posts for uncovered people
    # (pending/opt-out/failed) or a summary-only audience, and
    # never into a destination that already got a personal card
    # (the circular DM aggregate).
    from ..social.chat.notification_ledger import destination_scope as _dest_scope

    _summary_dest = _dest_scope(
        platform, str(key).partition(":")[2] or key)
    _summary_needed = bool(
        want_summary and new_activity
        and (not want_dm or uncovered_members > 0)
        and _summary_dest not in personal_destinations)
    if want_summary and new_activity and not _summary_needed:
        summary["summary_suppressed"] += 1
    if _summary_needed:
        cooldown = float(cfg.get("summary_cooldown_s") or 0)
        last_summary = float(
            extras.get("economy_claim_summary_at") or 0)
        # One summary per cooldown window per group (a stuck
        # DM retrying every pass must not re-post the summary
        # every pass); auto-claim receipts always announce.
        # Summary-only audience is exempt: the summary is its
        # only delivery, and its stamps already stop repeats
        # until something new is ready.
        if not want_dm \
                or uncovered_auto and announce_auto \
                or not cooldown \
                or now - last_summary >= cooldown:
            group_buttons: list[tuple[str, str]] = []
            if "daily" in ready_faucets:
                group_buttons.append((
                    "🌅 Claim daily", _scoped("daily", key)))
            if "mining" in ready_faucets:
                group_buttons.append(("⛏️ Mine", _scoped("mine", key)))
            if "quest" in ready_faucets:
                group_buttons.append((
                    "🏅 Quests", _scoped("quests", key)))
            bot_username = _public_bot_username(cfg, adapters)
            if pending_members and bot_username:
                # Deep-link Start button: tapping it starts the
                # public bot, which delivers the queued card.
                group_buttons.append((
                    "📩 Start bot",
                    f"https://t.me/{bot_username}?start=sparks"))
            text = _render_summary_card(
                surface, key,
                ready_members=(uncovered_members if want_dm
                               else ready_members),
                auto_count=(uncovered_auto
                            if want_dm and announce_auto
                            else auto_count if announce_auto
                            else 0),
                auto_sparks=auto_sparks if announce_auto else 0,
                cap_blocked=cap_count,
                faucets=sorted(ready_faucets),
                pending_members=pending_members)
            if pending_members and bot_username \
                    and platform.startswith("whatsapp"):
                text += (f"\nStart the bot: https://t.me/"
                         f"{bot_username}?start=sparks")
            # The ONE aggregate summary, claimed in the shared
            # ledger under the group scope: bot/userbot/public
            # views of this room post it once between them.
            # Identity = the underlying claim-event set (wave
            # 63): counts/rendering differ per route (auto vs
            # nudge, covered vs pending) and a count digest
            # minted a second aggregate for the same events —
            # the live bot+userbot duplicate.  A genuinely new
            # claim event changes the set and posts; the same
            # set never posts twice.  Summary-only audience has
            # no personal claims, so its identity is built from
            # the same per-person event ids directly.
            summary_claim = None
            event_ids = list(summary_event_ids)
            if not event_ids:
                for out in people_out:
                    person = out["person"]
                    stamp_keys = list(out["pending"].keys())
                    event_ids.extend(
                        f"{_claim_person(person)}:{eid}"
                        for eid in (
                            list(out.get("auto_events") or [])
                            + [_nudge_event(sk, out)
                               for sk in stamp_keys]))
            digest = hashlib.sha256(
                "|".join(sorted(set(event_ids)))
                .encode()).hexdigest()[:16]
            _summary_event_id = _event_id(
                key, "summary", digest)
            # Dedupe key chat|summary|event-set|day, claimed in
            # persisted stamps BEFORE sending (ledger or not):
            # restart after the summary landed never re-posts
            # the same aggregate.  Known failure rolls it back.
            _summary_stamp = "|".join(
                ("summary", _group_scope(key), digest, today))
            _summary_already = _summary_stamp in stamps
            if _summary_already:
                summary["summary_suppressed"] += 1
                if not want_dm:
                    for out in people_out:
                        delivered_stamps.update(out["pending"])
                    _commit_stamps()
            if ledger is not None and not _summary_already:
                summary_claim = ledger.claim_group_summary(
                    group_key=key,
                    event_key="id:" + _summary_event_id,
                    notification_class="economy",
                    surface=platform, now=now)
                if not summary_claim.claimed:
                    summary["summary_suppressed"] += 1
                    if not want_dm and summary_claim.reason \
                            == "already_delivered":
                        # Delivered elsewhere IS delivered:
                        # summary-only stamps commit. In-flight /
                        # unknown / exhausted winners may still
                        # fail — stamps stay uncommitted so a
                        # later pass re-nudges (breaker F7).
                        for out in people_out:
                            delivered_stamps.update(
                                out["pending"])
                        _commit_stamps()
            if not _summary_already and (
                    summary_claim is None
                    or summary_claim.claimed):
                stamps[_summary_stamp] = now
                extras["economy_claim_stamps"] = dict(stamps)
                surface.store.save()
                summary_sent, _serr, _in_flight, _sverdict = _deliver(
                    chat_ref.parse(key, kind="group"), text,
                    _dedupe_buttons(
                        group_buttons,
                        home_action=_scoped("quests", key)),
                    event_id=_summary_event_id)
                if summary_claim is not None:
                    if summary_sent:
                        ledger.mark_delivered(
                            summary_claim, surface=platform,
                            now=now)
                    elif _sverdict == "already_delivered":
                        summary["summary_suppressed"] += 1
                        _ms = getattr(
                            ledger, "mark_suppressed", None)
                        if callable(_ms):
                            _ms(summary_claim, surface=platform,
                                now=now)
                        if not want_dm:
                            for out in people_out:
                                delivered_stamps.update(
                                    out["pending"])
                            _commit_stamps()
                    elif _sverdict in ("skipped", "dry_run",
                                       "refused", "partial"):
                        summary["summary_suppressed"] += 1
                        ledger.release_claim(summary_claim)
                    elif _in_flight:
                        # Wave 81: unknown/queued summary leaves
                        # its claim in flight — mark_failed would
                        # open the failover copy of a summary that
                        # may already be live / queued once.
                        summary["summary_in_flight"] = \
                            summary.get("summary_in_flight", 0) + 1
                    else:
                        ledger.mark_failed(
                            summary_claim,
                            error="economy summary failed",
                            now=now)
                if not summary_sent and not _in_flight \
                        and _sverdict not in (
                            "already_delivered",):
                    # Provably not delivered: release the stamp
                    # claim so a later pass may retry once.
                    stamps.pop(_summary_stamp, None)
                    extras["economy_claim_stamps"] = dict(stamps)
                    surface.store.save()
            if summary_sent:
                extras["economy_claim_summary_at"] = now
                if not want_dm:
                    # Summary-only audience: the summary IS the
                    # nudge delivery, so its stamps commit.
                    for out in people_out:
                        delivered_stamps.update(out["pending"])
                _commit_stamps()

    if delivered_stamps:
        stamps.update(delivered_stamps)
        # Prune stamps older than 40 days so the extras block
        # stays bounded by activity, not by history.
        cutoff = now - 40 * 86400
        stamps = {k: v for k, v in stamps.items()
                  if float(v or 0) >= cutoff}
        extras["economy_claim_stamps"] = stamps
    if dm_delivered or summary_sent or pending_members:
        summary["nudged_groups"] += 1
        surface._audit(
            key, "economy_claim_card", auto=auto_count,
            nudges=sum(len(o["nudge_lines"])
                       for o in people_out),
            ready=ready_members, dm=dm_delivered,
            summary=summary_sent)
        # Fanout audit (wave 29): every bulk personal-card
        # pass names its trigger, surface and basis, so a
        # userbot texting every member can never again be
        # invisible in the record.
        from ..social.chat.notification_ledger import is_own_account_surface

        surface._audit(
            key, "economy_dm_fanout", trigger="economy_tick",
            surface=platform,
            basis=("userbot-opt-in"
                   if is_own_account_surface(platform)
                   and cfg.get("allow_userbot_dm")
                   else "bot-or-pending"),
            dm=dm_delivered, pending=pending_members,
            capped=summary["dm_capped"],
            cap=int(cfg.get("dm_max_per_pass") or 30))
    surface.store.save()


def _public_bot_username(cfg: dict[str, Any],
                         adapters: Any) -> str:
    """Public bot username for Start deep links: group config >
    env > a live bot adapter's own username.  Never invented."""
    name = str(cfg.get("public_bot_username") or "").strip()
    if name:
        return name.lstrip("@")
    for env_key in ("NM_PUBLIC_BOT_USERNAME",
                    "NM_TG_BOT_USERNAME"):
        name = os.environ.get(env_key, "").strip()
        if name:
            return name.lstrip("@")
    if isinstance(adapters, dict):
        for plat in ("telegram-bot", "telegram-public",
                     "telegram-personal"):
            adapter = adapters.get(plat)
            for attr in ("_bot_username", "bot_username"):
                name = str(getattr(adapter, attr, "") or "")
                if name.strip():
                    return name.strip().lstrip("@")
    return ""



from ..social.chat.notification_ledger import deliver_pending_sparks  # noqa: E402,F401  (re-export; canonical home is L4 ledger)
