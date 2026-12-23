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
- per claimed, economy-on group, per-member faucet modes from
  the group's ``economy_claims`` settings (``off`` | ``nudge``
  | ``auto``; quest defaults auto, daily/mining nudge — all
  configurable per group, read fresh every pass);
- auto-claims ride the organs themselves, so the ledger stays
  the idempotency authority (a second tick pays nobody twice);
- nudges batch into ONE designed card per group per pass with
  claim buttons that match what the card displays, plus
  individually copyable commands;
- dedupe stamps in the group's extras: a daily nudge fires
  once per member per day, a quest nudge once per quest
  period, a mining nudge at most every
  ``nudge_cooldown_s`` (configurable, 0 = every pass), a
  cap-blocked notice once per member/faucet/day;
- silent hours hold the whole pass for that group (nothing is
  claimed or nudged into the quiet; the next pass after the
  window does the work — held, never dropped);
- unclaimed groups and economy-off groups are skipped whole;
  every auto-claim and nudge card journals to the group audit.
"""
from __future__ import annotations

import contextlib
import time
from typing import Any

from ..agents.routine_jobs import (cadence_from_env,
                                   ensure_routine_job,
                                   parse_cadence,
                                   remove_job_by_name)

ECONOMY_JOB = "economy claim tick"
ECONOMY_SPEC = "every 15m"
ECONOMY_TOOL = "__economy_claim_tick__"
CADENCE_ENV = "NM_ECONOMY_CLAIM_CADENCE"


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


def _member_label(surface: Any, key: str, user_id: str) -> str:
    member = surface.member(key, user_id) or {}
    name = str(member.get("name") or member.get("username")
               or user_id)
    return name


def _render_card(surface: Any, key: str,
                 auto_lines: list[str],
                 nudge_lines: list[str],
                 buttons: list[list[tuple[str, str]]]) -> str:
    from ..social.chat.typography import Card, cmd

    card = Card("economy", title="Sparks waiting", icon="✨")
    if auto_lines:
        card.block_lines(auto_lines, title="Auto-claimed")
    if nudge_lines:
        card.block_lines(nudge_lines, title="Ready to claim")
    card.note(
        "tap a button, or copy a command: " + cmd("/daily")
        + " · " + cmd("/mine") + " · " + cmd("/quests")
        + " — modes are per-group (economy_claims: "
        "off|nudge|auto per faucet)")
    return surface._card_render(key, card)


def run_economy_claim_tick_once(
        *, context: Any = None, surface: Any = None,
        workspace_dir: Any = None, now: float | None = None,
        send: Any = None, adapters: Any = None) -> dict[str, Any]:
    """One economy-claim pass over claimed, economy-on groups.

    ``send`` is ``(platform, chat, text, *, buttons,
    parse_mode) -> result`` (the rhythm tick's contract); when
    absent it is built from the context gateway.  With no
    sender the pass still auto-claims (the ledger work needs
    no transport) but nudges hold — a nudge stamp is only
    written when its card actually went out, so an undelivered
    reminder is retried next pass, never consumed silently.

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
        "nudged_groups": 0, "cap_blocked": 0, "held": 0,
        "skipped": 0, "failed": []}
    today = time.strftime("%Y-%m-%d", time.gmtime(now))

    for key in sorted(surface.store.data.keys()):
        try:
            if surface.is_channel(key):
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
        try:
            _tick_group(surface, key, platform, now, today,
                        send, summary, ChatRef)
        except Exception as exc:  # noqa: BLE001 - one bad group
            summary["failed"].append({"group": key,
                                      "error": str(exc)})
    try:
        from .department import record_community_outcome

        record_community_outcome(
            "economy_claim_tick", not summary["failed"],
            detail=f"groups={summary['groups']} "
                   f"auto_claimed={summary['auto_claimed']} "
                   f"nudged={summary['nudged_groups']} "
                   f"held={summary['held']} "
                   f"failed={len(summary['failed'])}",
            status=None if not summary["failed"] else "errored")
    except Exception:  # noqa: BLE001 - learning never breaks a tick
        pass
    return summary


def _tick_group(surface: Any, key: str, platform: str,
                now: float, today: str, send: Any,
                summary: dict[str, Any], chat_ref: Any) -> None:
    from ..community.group_economy import QUESTS
    from ..social.chat.typography import cmd

    cfg = surface.economy_claim_cfg(key)
    econ = surface.economy
    extras = surface._extras(key)
    stamps: dict[str, Any] = dict(
        extras.get("economy_claim_stamps") or {})
    summary["groups"] += 1
    auto_lines: list[str] = []
    nudge_lines: list[str] = []
    buttons: list[list[tuple[str, str]]] = []
    pending_stamps: dict[str, Any] = {}

    def _stamped(stamp_key: str) -> bool:
        return stamp_key in stamps or stamp_key in pending_stamps

    def _stamp(stamp_key: str) -> None:
        pending_stamps[stamp_key] = now

    members = [uid for uid, rec in
               sorted(surface.members(key).items())
               if uid and not (rec or {}).get("is_bot")
               and not str(uid).startswith(("bank:", "jackpot:"))]
    for user_id in members:
        label = _member_label(surface, key, user_id)
        # ── quests ──────────────────────────────────────────
        if cfg["quest"] != "off":
            progress = econ.quest_progress(key, user_id, now)
            for quest_id, quest in progress.items():
                if not quest.get("complete") \
                        or quest.get("claimed") \
                        or quest.get("locked"):
                    # A locked welcome-chain step is neither
                    # claimable nor cap-blocked: the earlier steps
                    # must complete first.  Counting it as
                    # cap-blocked mislabels it and nudges a claim
                    # button that cannot pay.
                    continue
                # The member-aware bucket: calendar for
                # daily/weekly, the member's join epoch for
                # welcome — the same bucket claim_quest records
                # the claim under.  _period_key("welcome", now)
                # embeds the raw timestamp, so a cap stamp written
                # on one pass never matched the next pass's key
                # and the quest re-nudged every pass.
                period = econ._quest_period_key(
                    key, user_id, QUESTS[quest_id]["period"], now)
                if cfg["quest"] == "auto":
                    if not econ.is_verified(key, user_id):
                        econ.verify_member(key, user_id)
                    entry = econ.claim_quest(key, user_id,
                                             quest_id, now=now)
                    if entry is not None:
                        summary["auto_claimed"] += 1
                        surface._audit(
                            key, "economy_auto_claim",
                            user_id=user_id, faucet="quest",
                            quest=quest_id,
                            amount=int(entry.amount))
                        if cfg.get("announce_auto", True):
                            auto_lines.append(
                                f"🏅 {label} — quest "
                                f"**{quest['name']}** "
                                f"+{int(entry.amount)} sparks")
                        continue
                    # Complete but unpayable: the group's earn
                    # cap is the blocker (verified above, not
                    # yet claimed).  Surface it, deduped.
                    summary["cap_blocked"] += 1
                    stamp_key = (f"cap:quest:{user_id}:"
                                 f"{quest_id}:{period}")
                    if not _stamped(stamp_key):
                        _stamp(stamp_key)
                        nudge_lines.append(
                            f"🧢 {label} — quest "
                            f"**{quest['name']}** is complete "
                            f"but the earn cap blocks the "
                            f"payout; it stays claimable: "
                            + cmd(f"/quests claim {quest_id}"))
                        buttons.append([(
                            f"🏅 Claim {quest['name']}",
                            f"quests claim {quest_id}")])
                else:  # nudge
                    stamp_key = (f"nudge:quest:{user_id}:"
                                 f"{quest_id}:{period}")
                    if _stamped(stamp_key):
                        continue
                    _stamp(stamp_key)
                    nudge_lines.append(
                        f"🏅 {label} — quest "
                        f"**{quest['name']}** complete "
                        f"(+{int(quest['reward'])}): "
                        + cmd(f"/quests claim {quest_id}"))
                    buttons.append([(
                        f"🏅 Claim {quest['name']}",
                        f"quests claim {quest_id}")])
        # ── daily ───────────────────────────────────────────
        if cfg["daily"] != "off":
            status = surface.daily_status(key, user_id, now=now)
            if not status["claimed_today"]:
                if cfg["daily"] == "auto":
                    result = surface.daily_claim(key, user_id,
                                                 now=now)
                    if result.get("ok"):
                        summary["auto_claimed"] += 1
                        surface._audit(
                            key, "economy_auto_claim",
                            user_id=user_id, faucet="daily",
                            amount=int(result["amount"]))
                        if cfg.get("announce_auto", True):
                            auto_lines.append(
                                f"🌅 {label} — daily "
                                f"+{int(result['amount'])} "
                                f"sparks (streak "
                                f"{int(result['streak'])})")
                    elif result.get("reason") == "cap":
                        summary["cap_blocked"] += 1
                        stamp_key = f"cap:daily:{user_id}:{today}"
                        if not _stamped(stamp_key):
                            _stamp(stamp_key)
                            nudge_lines.append(
                                f"🧢 {label} — daily is ready "
                                f"but the earn cap blocks it; "
                                f"claim when it lifts: "
                                + cmd("/daily"))
                            buttons.append(
                                [("🌅 Claim daily", "daily")])
                else:
                    stamp_key = f"nudge:daily:{user_id}:{today}"
                    if not _stamped(stamp_key):
                        _stamp(stamp_key)
                        streak = int(status["streak"] or 0)
                        nudge_lines.append(
                            f"🌅 {label} — daily unclaimed"
                            + (f" (streak {streak} at risk)"
                               if streak else "")
                            + ": " + cmd("/daily"))
                        buttons.append(
                            [("🌅 Claim daily", "daily")])
        # ── mining ──────────────────────────────────────────
        if cfg["mining"] != "off":
            mstatus = econ.mining_status(key, user_id, now=now)
            if mstatus["ready"]:
                if cfg["mining"] == "auto":
                    if not econ.is_verified(key, user_id):
                        econ.verify_member(key, user_id)
                    entry = econ.mining_claim(key, user_id,
                                              now=now)
                    if entry is not None:
                        summary["auto_claimed"] += 1
                        surface._audit(
                            key, "economy_auto_claim",
                            user_id=user_id, faucet="mining",
                            amount=int(entry.amount))
                        if cfg.get("announce_auto", True):
                            auto_lines.append(
                                f"⛏️ {label} — mining "
                                f"+{int(entry.amount)} sparks")
                    else:
                        summary["cap_blocked"] += 1
                        stamp_key = f"cap:mining:{user_id}:{today}"
                        if not _stamped(stamp_key):
                            _stamp(stamp_key)
                            nudge_lines.append(
                                f"🧢 {label} — mining is ready "
                                f"but the earn cap blocks it: "
                                + cmd("/mine"))
                            buttons.append(
                                [("⛏️ Mine", "mine")])
                else:
                    cooldown = float(
                        cfg.get("nudge_cooldown_s") or 0)
                    stamp_key = f"nudge:mining:{user_id}"
                    last = float(stamps.get(stamp_key) or 0)
                    if cooldown and now - last < cooldown:
                        pass
                    elif stamp_key in pending_stamps:
                        pass
                    else:
                        _stamp(stamp_key)
                        nudge_lines.append(
                            f"⛏️ {label} — mining ready "
                            f"(+{int(mstatus['rate'])}): "
                            + cmd("/mine"))
                        buttons.append([("⛏️ Mine", "mine")])

    if not auto_lines and not nudge_lines:
        # Nothing to say.  Stamps only ever ride a delivered
        # card, so a quiet pass writes nothing.
        surface.store.save()
        return
    if send is None:
        # Auto-claims already landed in the ledger (audited);
        # the card — and its nudge stamps — hold for a pass
        # with a live sender.
        summary["sender_error"] = (
            "economy claim tick has no live sender; nudges "
            "hold for the next pass")
        surface.store.save()
        return
    # Dedupe identical buttons (many members, one daily button)
    # while keeping every displayed faucet tappable; Home rides
    # every card.
    seen: set[str] = set()
    flat: list[tuple[str, str]] = []
    for row in buttons:
        for label_btn, action in row:
            if action not in seen:
                seen.add(action)
                flat.append((label_btn, action))
    flat.append(("🏠 Home", "quests"))
    button_rows = [flat[i:i + 2]
                   for i in range(0, len(flat), 2)]
    text = _render_card(surface, key, auto_lines, nudge_lines,
                        button_rows)
    mode = ("HTML" if platform.startswith("telegram")
            and "<" in text else "")
    result = send(platform, chat_ref.parse(key, kind="group"),
                  text, buttons=button_rows, parse_mode=mode)
    sent_ok = result if isinstance(result, bool) else bool(
        getattr(result, "ok", False))
    if sent_ok:
        stamps.update(pending_stamps)
        # Prune stamps older than 40 days so the extras block
        # stays bounded by activity, not by history.
        cutoff = now - 40 * 86400
        stamps = {k: v for k, v in stamps.items()
                  if float(v or 0) >= cutoff}
        extras["economy_claim_stamps"] = stamps
        summary["nudged_groups"] += 1
        surface._audit(key, "economy_claim_card",
                       auto=len(auto_lines),
                       nudges=len(nudge_lines))
    surface.store.save()
