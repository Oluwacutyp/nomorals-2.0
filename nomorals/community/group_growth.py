"""Group growth organ: welcome quests, referrals, directory,
member-of-the-week, and add-the-bot links — pure logic, no I/O.

This is the decision layer for growing a group. It owns *what the
rules are*; the surfaces (group surface / runtime / site / tools)
own persistence, platform calls, and actually paying sparks:

* **Welcome quest chain** — an ordered chain of first-steps quests
  (say hello → join in → play → help → show up) evaluated from the
  activity kinds the economy already records (``message``,
  ``game_play``, ``helpful_answer``, ``event_attend`` …). Progress
  counts only activity at/after the member's join epoch, and a step
  is claimable only once every earlier step is complete, so the
  chain reads as a path, not a pile. The economy organ mirrors the
  chain into its QUESTS table under period ``"welcome"`` (see
  :mod:`nomorals.community.group_economy`); this module is the
  definition + the pure evaluation both sides share.
* **Referrals** — attribution records, vesting, and clawback.
  A join is attributed to an inviter only from a real signal: the
  adder on a join service message, a per-member referral invite
  link (named ``ref:<code>``), or a chat-member update carrying
  the invite link. The reward does not pay at join: it *vests*
  after the invitee has stayed (and, optionally, been active) for
  ``referral_vest_days``. If the invitee leaves before vesting the
  record voids; if they leave inside the clawback window after
  payment, the surface is told to claw the reward back. This
  module decides; the surface records/pays/reverses.
* **Directory** — the public listing shape for a group (title,
  blurb, tags, join link, visibility) and ranked search over it.
  Only ``public`` groups are listed; ``unlisted`` groups are
  reachable by link but never appear; ``private`` never appears
  and carries no join link in the entry.
* **Member of the week** — windowed scoring over activity rows
  and ledger rows. Boards elsewhere are cumulative; this scores
  only the window, so last month's champion cannot coast.
* **Add-the-bot** — Telegram ``startgroup`` deep links with an
  admin-rights preset (minimal / recommended / full) and an
  encoded payload (referral/source attribution) that round-trips
  through :func:`decode_startgroup_payload` wherever Telegram
  surfaces it (a /start carrying it); the bot-added landing
  itself arrives as my_chat_member (telegram.py meta).

Settings: :data:`GROWTH_SETTING_DEFAULTS` is the one defaults
table. Every cap is ``None`` = unlimited by default (user rule:
no hard caps; a limit exists only when a group's admins set one).
:func:`merge_growth_settings` folds stored settings over the
defaults and validates, so surfaces never re-implement that.

Isolation: stdlib only. No owner data, no store, no platform.
Inputs are plain dicts/objects the caller already holds.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from collections.abc import Iterable
from typing import Any

__all__ = [
    "GROWTH_SETTING_DEFAULTS",
    "VISIBILITIES",
    "WELCOME_CHAIN",
    "ADMIN_RIGHTS_PRESETS",
    "MOTW_ACTIVITY_WEIGHTS",
    "merge_growth_settings",
    "normalize_visibility",
    "welcome_quest_id",
    "evaluate_welcome_chain",
    "make_referral_code",
    "referral_link_name",
    "parse_referral_link_name",
    "new_referral_record",
    "attribute_referral",
    "referral_transition",
    "referral_summary",
    "directory_entry",
    "is_directory_listed",
    "search_directory",
    "motw_window",
    "motw_scores",
    "member_of_the_week",
    "encode_startgroup_payload",
    "decode_startgroup_payload",
    "addbot_link",
    "addbot_links",
]

_DAY = 86400.0

#: Group visibility. ``public`` = listed in the directory;
#: ``unlisted`` = reachable by link/id, never listed (the default
#: for existing groups — nobody is published by surprise);
#: ``private`` = never listed, no join link published.
VISIBILITIES: tuple[str, ...] = ("public", "unlisted", "private")
DEFAULT_VISIBILITY = "unlisted"

#: The one growth-settings defaults table. Caps are None =
#: unlimited; durations/counts are the sensible defaults a group
#: can override. Surfaces store overrides under a ``growth`` key
#: in the group's settings and read them back through
#: :func:`merge_growth_settings`.
GROWTH_SETTING_DEFAULTS: dict[str, Any] = {
    # welcome chain
    "welcome_quests_enabled": True,
    "welcome_window_days": None,      # None = chain never expires
    # referrals
    "referrals_enabled": True,
    "referral_reward": 25,            # sparks, matches EARN_TABLE
    "referral_vest_days": 7.0,        # invitee must stay this long
    "referral_min_activity": 1,       # invitee activities to vest
    "referral_clawback_days": 7.0,    # leave within this after pay
    "referral_max_per_inviter": None,  # cap: None = unlimited
    "referral_reward_cap": None,       # sparks/inviter cap: None
    # directory
    "visibility": DEFAULT_VISIBILITY,
    "directory_blurb": "",
    "directory_tags": [],
    "directory_join_link": "",
    # member of the week
    "motw_enabled": True,
    "motw_window_days": 7.0,
    "motw_min_score": 1,
    # add-the-bot
    "addbot_preset": "recommended",
}

_BOOL_KEYS = ("welcome_quests_enabled", "referrals_enabled",
              "motw_enabled")
_CAP_KEYS = ("welcome_window_days", "referral_max_per_inviter",
             "referral_reward_cap")
_NONNEG_KEYS = ("referral_reward", "referral_vest_days",
                "referral_min_activity", "referral_clawback_days",
                "motw_window_days", "motw_min_score")


def normalize_visibility(value: Any) -> str:
    """A visibility string, or the safe default for anything else."""
    v = str(value or "").strip().lower()
    return v if v in VISIBILITIES else DEFAULT_VISIBILITY


def merge_growth_settings(stored: Any) -> dict[str, Any]:
    """Stored growth settings folded over the defaults, validated.

    Unknown keys are dropped (a typo must not silently become a
    setting), caps keep ``None`` = unlimited, negative numbers
    clamp to 0, tags normalize to a clean list of strings. Never
    raises — settings are user-shaped data."""
    out: dict[str, Any] = dict(GROWTH_SETTING_DEFAULTS)
    out["directory_tags"] = []
    if not isinstance(stored, dict):
        return out
    for key in _BOOL_KEYS:
        if key in stored:
            out[key] = bool(stored[key])
    for key in _CAP_KEYS:
        if key in stored:
            value = stored[key]
            if value is None:
                out[key] = None
            else:
                try:
                    out[key] = max(0.0, float(value))
                except (TypeError, ValueError):
                    out[key] = None
    for key in _NONNEG_KEYS:
        if key in stored:
            try:
                out[key] = max(0.0, float(stored[key]))
            except (TypeError, ValueError):
                pass
    # Whole-number settings stay whole.
    for key in ("referral_reward", "referral_min_activity",
                "motw_min_score"):
        out[key] = int(out[key])
    if "visibility" in stored:
        out["visibility"] = normalize_visibility(stored["visibility"])
    for key in ("directory_blurb", "directory_join_link"):
        if key in stored:
            out[key] = str(stored[key] or "").strip()[:500]
    if "directory_tags" in stored:
        raw = stored["directory_tags"]
        if isinstance(raw, str):
            raw = raw.split(",")
        tags: list[str] = []
        for tag in raw if isinstance(raw, (list, tuple)) else []:
            clean = str(tag or "").strip().lower().lstrip("#")[:32]
            if clean and clean not in tags:
                tags.append(clean)
        out["directory_tags"] = tags
    if "addbot_preset" in stored:
        preset = str(stored["addbot_preset"] or "").strip().lower()
        if preset in ADMIN_RIGHTS_PRESETS:
            out["addbot_preset"] = preset
    return out


def _field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _ts(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


# ── welcome quest chain ─────────────────────────────────────────────

#: The chain, in order. ``kind`` is an activity kind the economy
#: already records; ``need`` counts that kind since the join epoch.
#: Rewards are sparks. The economy mirrors these as QUESTS entries
#: ``welcome_<id>`` with period ``"welcome"``.
WELCOME_CHAIN: tuple[dict[str, Any], ...] = (
    {"id": "say_hello", "name": "Say Hello", "kind": "message",
     "need": 1, "reward": 10,
     "blurb": "Send your first message in the group"},
    {"id": "join_in", "name": "Join In", "kind": "message",
     "need": 10, "reward": 20,
     "blurb": "Send 10 messages in the group"},
    {"id": "play_along", "name": "Play Along", "kind": "game_play",
     "need": 1, "reward": 20,
     "blurb": "Play a game in the group"},
    {"id": "be_helpful", "name": "Be Helpful",
     "kind": "helpful_answer", "need": 1, "reward": 30,
     "blurb": "Have an answer marked helpful"},
    {"id": "show_up", "name": "Show Up", "kind": "event_attend",
     "need": 1, "reward": 30,
     "blurb": "Attend a group event"},
    {"id": "bring_a_friend", "name": "Bring a Friend",
     "kind": "invite_joined", "need": 1, "reward": 40,
     "blurb": "Invite someone who joins and stays"},
)


def welcome_quest_id(step_id: str) -> str:
    """The economy QUESTS id for one chain step."""
    return f"welcome_{step_id}"


def evaluate_welcome_chain(
    activities: Iterable[Any],
    member: str,
    *,
    joined_ts: float = 0.0,
    claimed: Iterable[str] = (),
    settings: dict[str, Any] | None = None,
    now: float | None = None,
    chain: Iterable[dict[str, Any]] = WELCOME_CHAIN,
) -> list[dict[str, Any]]:
    """Evaluate the welcome chain for one member from activity rows.

    ``activities`` are economy activity rows (``{member, kind,
    ts}`` dicts or objects). Only rows for ``member`` at/after
    ``joined_ts`` count (``joined_ts`` 0 = count everything — a
    member who predates join records still gets their chain).
    ``claimed`` holds step ids (or ``welcome_<id>`` quest ids)
    already paid. Each row: ``{id, quest_id, name, blurb, kind,
    have, need, reward, complete, claimed, locked, claimable,
    expired}``. A step is ``locked`` while an earlier step is
    incomplete; ``claimable`` = complete, unclaimed, unlocked,
    unexpired, chain enabled."""
    cfg = merge_growth_settings(settings)
    now = now if now is not None else time.time()
    claimed_ids = {str(c).removeprefix("welcome_") for c in claimed}
    window = cfg["welcome_window_days"]
    expired = bool(
        window is not None and joined_ts > 0
        and now > joined_ts + float(window) * _DAY)
    counts: dict[str, int] = {}
    for row in activities or []:
        if str(_field(row, "member", "")) != str(member):
            continue
        ts = _ts(_field(row, "ts", 0.0))
        if joined_ts > 0 and ts < joined_ts:
            continue
        kind = str(_field(row, "kind", "") or "")
        counts[kind] = counts.get(kind, 0) + 1
    out: list[dict[str, Any]] = []
    earlier_complete = True
    for step in chain:
        have = counts.get(str(step["kind"]), 0)
        need = int(step["need"])
        complete = have >= need
        is_claimed = str(step["id"]) in claimed_ids
        locked = not earlier_complete
        out.append({
            "id": str(step["id"]),
            "quest_id": welcome_quest_id(str(step["id"])),
            "name": str(step["name"]),
            "blurb": str(step["blurb"]),
            "kind": str(step["kind"]),
            "have": have, "need": need,
            "reward": int(step["reward"]),
            "complete": complete,
            "claimed": is_claimed,
            "locked": locked,
            "expired": expired,
            "claimable": bool(
                complete and not is_claimed and not locked
                and not expired and cfg["welcome_quests_enabled"]),
        })
        earlier_complete = earlier_complete and complete
    return out


# ── referrals ───────────────────────────────────────────────────────

_REF_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{4,32}$")


def make_referral_code(group_id: str, member: str) -> str:
    """A member's stable referral code in one group.

    Deterministic (same group+member → same code, so re-asking for
    your link never mints a second identity), short enough to ride
    an invite-link name (``ref:<code>`` ≤ 32 chars)."""
    digest = hashlib.sha256(
        f"ref:{group_id}:{member}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest[:9]).decode().rstrip("=")


def referral_link_name(code: str) -> str:
    """The invite-link name carrying a referral code."""
    return f"ref:{str(code or '').strip()}"[:32]


def parse_referral_link_name(name: Any) -> str | None:
    """The referral code in an invite-link name, or None.

    Accepts the ``ref:<code>`` shape this system mints; anything
    else (a human-named link, junk) is not attribution."""
    text = str(name or "").strip()
    if not text.lower().startswith("ref:"):
        return None
    code = text[4:].strip()
    return code if _REF_CODE_RE.match(code) else None


def new_referral_record(
    group_id: str,
    inviter: str,
    invitee: str,
    *,
    code: str = "",
    source: str = "",
    now: float | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One attribution record, pending vesting.

    ``source`` names the signal that attributed the join:
    ``"adder"`` (join service message), ``"invite_link"``
    (per-member referral link), ``"chat_member"`` (member update
    carrying the link), ``"addbot"`` (startgroup payload)."""
    cfg = merge_growth_settings(settings)
    now = now if now is not None else time.time()
    return {
        "id": "ref_" + hashlib.sha256(
            f"{group_id}:{inviter}:{invitee}:{now}".encode()
        ).hexdigest()[:12],
        "group": str(group_id),
        "inviter": str(inviter),
        "invitee": str(invitee),
        "code": str(code or make_referral_code(group_id, inviter)),
        "source": str(source or ""),
        "joined_ts": now,
        "status": "pending",   # pending|vested|paid|void|clawed_back
        "reward": int(cfg["referral_reward"]),
        "vest_at": now + float(cfg["referral_vest_days"]) * _DAY,
        "paid_ts": 0.0,
        "clawback_until": 0.0,
        "resolved_ts": 0.0,
        "reason": "",
    }


def attribute_referral(
    records: Iterable[dict[str, Any]],
    group_id: str,
    invitee: str,
    *,
    inviter: str = "",
    code: str = "",
    source: str = "",
    now: float | None = None,
    settings: dict[str, Any] | None = None,
    code_owner: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """Decide whether a join attributes to an inviter.

    Returns ``(record, "")`` to store, or ``(None, reason)``.
    The inviter comes from the adder signal (``inviter``) or from
    resolving a referral ``code`` to its owner (``code_owner`` —
    the surface resolves codes against its member ledger; this
    organ never guesses an owner). Refusals: referrals disabled,
    no inviter signal, self-invite, the invitee already attributed
    in this group (first attribution wins — a later link cannot
    steal a join), or the inviter's configured cap reached."""
    cfg = merge_growth_settings(settings)
    if not cfg["referrals_enabled"]:
        return None, "referrals disabled"
    inviter = str(inviter or code_owner or "").strip()
    invitee = str(invitee or "").strip()
    if not inviter or not invitee:
        return None, "no inviter signal"
    if inviter == invitee:
        return None, "self-invite"
    rows = [r for r in records or [] if isinstance(r, dict)]
    for row in rows:
        if (str(row.get("group")) == str(group_id)
                and str(row.get("invitee")) == invitee
                and str(row.get("status")) not in ("void",)):
            return None, "already attributed"
    cap = cfg["referral_max_per_inviter"]
    if cap is not None:
        mine = sum(1 for r in rows
                   if str(r.get("group")) == str(group_id)
                   and str(r.get("inviter")) == inviter
                   and str(r.get("status")) in
                   ("pending", "vested", "paid"))
        if mine >= float(cap):
            return None, "inviter cap reached"
    reward_cap = cfg["referral_reward_cap"]
    if reward_cap is not None:
        earned = sum(int(r.get("reward") or 0) for r in rows
                     if str(r.get("group")) == str(group_id)
                     and str(r.get("inviter")) == inviter
                     and str(r.get("status")) == "paid")
        if earned + int(cfg["referral_reward"]) > float(reward_cap):
            return None, "inviter reward cap reached"
    return new_referral_record(
        group_id, inviter, invitee, code=code, source=source,
        now=now, settings=cfg), ""


def referral_transition(
    record: dict[str, Any],
    *,
    now: float | None = None,
    invitee_present: bool = True,
    invitee_activity: int = 0,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """What should happen to one referral record right now.

    Returns ``{action, record, reason}`` where ``action`` is
    ``"none"`` (still pending / already resolved), ``"pay"``
    (vested — the surface pays the inviter, records the
    ``invite_joined`` activity, and stores the returned record),
    ``"void"`` (invitee left before vesting — no pay, ever), or
    ``"clawback"`` (invitee left inside the clawback window after
    payment — the surface reverses the reward). The returned
    record is a copy; the input is never mutated."""
    cfg = merge_growth_settings(settings)
    now = now if now is not None else time.time()
    out = dict(record or {})
    status = str(out.get("status") or "pending")
    if status in ("void", "clawed_back"):
        return {"action": "none", "record": out, "reason": status}
    if status == "paid":
        until = _ts(out.get("clawback_until"))
        if not invitee_present and until and now <= until:
            out.update(status="clawed_back", resolved_ts=now,
                       reason="invitee left inside clawback window")
            return {"action": "clawback", "record": out,
                    "reason": out["reason"]}
        return {"action": "none", "record": out, "reason": "paid"}
    # pending / vested
    if not invitee_present:
        out.update(status="void", resolved_ts=now,
                   reason="invitee left before vesting")
        return {"action": "void", "record": out,
                "reason": out["reason"]}
    vest_at = _ts(out.get("vest_at")) or (
        _ts(out.get("joined_ts"))
        + float(cfg["referral_vest_days"]) * _DAY)
    if now < vest_at:
        return {"action": "none", "record": out,
                "reason": "vesting"}
    if int(invitee_activity) < int(cfg["referral_min_activity"]):
        return {"action": "none", "record": out,
                "reason": "invitee not active enough to vest"}
    out.update(
        status="paid", paid_ts=now,
        clawback_until=now
        + float(cfg["referral_clawback_days"]) * _DAY,
        reason="vested")
    return {"action": "pay", "record": out, "reason": "vested"}


def referral_summary(
    records: Iterable[dict[str, Any]],
    group_id: str,
    member: str,
) -> dict[str, Any]:
    """One inviter's referral standing in a group."""
    mine = [r for r in records or [] if isinstance(r, dict)
            and str(r.get("group")) == str(group_id)
            and str(r.get("inviter")) == str(member)]
    by_status: dict[str, int] = {}
    for row in mine:
        status = str(row.get("status") or "pending")
        by_status[status] = by_status.get(status, 0) + 1
    return {
        "member": str(member),
        "code": make_referral_code(group_id, member),
        "total": len(mine),
        "by_status": by_status,
        "paid": by_status.get("paid", 0),
        "pending": by_status.get("pending", 0),
        "earned": sum(int(r.get("reward") or 0) for r in mine
                      if str(r.get("status")) == "paid"),
        "records": mine,
    }


# ── directory ───────────────────────────────────────────────────────

def directory_entry(
    key: str,
    *,
    title: str = "",
    blurb: str = "",
    tags: Iterable[str] = (),
    visibility: str = DEFAULT_VISIBILITY,
    join_link: str = "",
    members: int = 0,
    slug: str = "",
) -> dict[str, Any]:
    """The public directory shape for one group.

    A ``private`` group's entry carries no join link even if one
    was supplied — the shape itself refuses to publish it."""
    vis = normalize_visibility(visibility)
    cfg = merge_growth_settings(
        {"directory_tags": list(tags or [])})
    return {
        "key": str(key),
        "slug": str(slug or ""),
        "title": str(title or "").strip(),
        "blurb": str(blurb or "").strip()[:500],
        "tags": cfg["directory_tags"],
        "visibility": vis,
        "join_link": ("" if vis == "private"
                      else str(join_link or "").strip()),
        "members": max(0, int(members or 0)),
        "listed": vis == "public",
    }


def is_directory_listed(entry: dict[str, Any]) -> bool:
    """Only public groups appear in the directory."""
    return normalize_visibility(
        (entry or {}).get("visibility")) == "public"


def search_directory(
    entries: Iterable[dict[str, Any]],
    query: str = "",
    *,
    tag: str = "",
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Ranked directory search over listed (public) entries only.

    Title matches rank above tag matches above blurb matches;
    ties break by member count, then title — deterministic.
    ``limit`` None = no cap."""
    q = str(query or "").strip().lower()
    want_tag = str(tag or "").strip().lower().lstrip("#")
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in entries or []:
        if not isinstance(entry, dict) or not is_directory_listed(entry):
            continue
        tags = [str(t).lower() for t in entry.get("tags") or []]
        if want_tag and want_tag not in tags:
            continue
        if not q:
            score = 0
        elif q in str(entry.get("title") or "").lower():
            score = 3
        elif any(q in t for t in tags):
            score = 2
        elif q in str(entry.get("blurb") or "").lower():
            score = 1
        else:
            continue
        scored.append((score, entry))
    scored.sort(key=lambda pair: (
        -pair[0],
        -int(pair[1].get("members") or 0),
        str(pair[1].get("title") or "").lower(),
        str(pair[1].get("key") or "")))
    out = [entry for _score, entry in scored]
    return out[:int(limit)] if limit is not None else out


# ── member of the week ──────────────────────────────────────────────

#: Activity-kind weights for MOTW scoring. Mirrors the economy's
#: hashrate weights so the two engagement numbers agree in spirit.
MOTW_ACTIVITY_WEIGHTS: dict[str, int] = {
    "helpful_answer": 3,
    "event_host": 5,
    "event_attend": 2,
    "invite_joined": 4,
    "quest": 4,
    "game_play": 2,
    "trivia_win": 2,
    "streak_day": 1,
    "message": 1,
}


def motw_window(
    now: float | None = None,
    *,
    window_days: float = 7.0,
) -> tuple[float, float]:
    """The rolling ``[start, end)`` MOTW window ending at ``now``."""
    now = now if now is not None else time.time()
    return now - max(0.0, float(window_days)) * _DAY, now


def motw_scores(
    activities: Iterable[Any] = (),
    ledger_rows: Iterable[Any] = (),
    *,
    start: float,
    end: float,
    weights: dict[str, int] | None = None,
    exclude: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Windowed member scores from activity + ledger rows.

    Activity rows (``{member, kind, ts}``) score by kind weight;
    ledger rows (``{member, kind, amount, ts}`` dicts or
    LedgerEntry objects) add earned sparks at 1 point per 10
    (positive ``earn``/``mining`` legs only — transfers and wagers
    are the member's own money moving, not contribution). Only
    rows inside ``[start, end)`` count. Ranked best first, ties
    by member id for determinism."""
    weights = weights if weights is not None else MOTW_ACTIVITY_WEIGHTS
    excluded = {str(m) for m in exclude or ()}
    scores: dict[str, dict[str, Any]] = {}

    def _row(member: str) -> dict[str, Any]:
        return scores.setdefault(member, {
            "member": member, "score": 0, "activities": 0,
            "earned": 0, "by_kind": {}})

    for row in activities or []:
        member = str(_field(row, "member", "") or "")
        ts = _ts(_field(row, "ts", 0.0))
        if not member or member in excluded or not (start <= ts < end):
            continue
        kind = str(_field(row, "kind", "") or "")
        entry = _row(member)
        entry["score"] += int(weights.get(kind, 1))
        entry["activities"] += 1
        entry["by_kind"][kind] = entry["by_kind"].get(kind, 0) + 1
    for row in ledger_rows or []:
        member = str(_field(row, "member", "") or "")
        ts = _ts(_field(row, "ts", 0.0))
        amount = _field(row, "amount", 0)
        try:
            amount = int(amount or 0)
        except (TypeError, ValueError):
            amount = 0
        if (not member or member in excluded
                or not (start <= ts < end) or amount <= 0
                or str(_field(row, "kind", "") or "")
                not in ("earn", "mining")):
            continue
        entry = _row(member)
        entry["earned"] += amount
        entry["score"] += amount // 10
    ranked = sorted(
        scores.values(),
        key=lambda r: (-r["score"], -r["activities"], r["member"]))
    for index, entry in enumerate(ranked):
        entry["rank"] = index + 1
    return ranked


def member_of_the_week(
    activities: Iterable[Any] = (),
    ledger_rows: Iterable[Any] = (),
    *,
    now: float | None = None,
    settings: dict[str, Any] | None = None,
    exclude: Iterable[str] = (),
) -> dict[str, Any]:
    """The MOTW verdict: winner + ranked board + the window.

    ``winner`` is None when the feature is disabled or nobody
    reached ``motw_min_score`` in the window — an empty week
    crowns nobody, never a zero-score member."""
    cfg = merge_growth_settings(settings)
    now = now if now is not None else time.time()
    start, end = motw_window(
        now, window_days=float(cfg["motw_window_days"]))
    board = motw_scores(activities, ledger_rows, start=start,
                        end=end, exclude=exclude)
    winner = None
    if cfg["motw_enabled"] and board \
            and board[0]["score"] >= int(cfg["motw_min_score"]):
        winner = board[0]
    return {
        "winner": winner,
        "board": board,
        "window_start": start,
        "window_end": end,
        "window_days": float(cfg["motw_window_days"]),
        "enabled": bool(cfg["motw_enabled"]),
    }


# ── add-the-bot deep links ──────────────────────────────────────────

#: Telegram admin-rights presets for ``startgroup`` links. Rights
#: are the Bot API's admin permission names; the picker shows them
#: pre-ticked and the group admin can untick any of them — a
#: preset is a request, never a grant.
ADMIN_RIGHTS_PRESETS: dict[str, tuple[str, ...]] = {
    "minimal": (
        "delete_messages", "restrict_members", "invite_users",
    ),
    "recommended": (
        "change_info", "delete_messages", "restrict_members",
        "invite_users", "pin_messages", "manage_chat",
        "manage_topics",
        # /tag (setChatMemberTag) is gated on this right; no
        # preset requested it, so a group that onboarded via
        # /addbot could never use tags (wave17 rights audit).
        "manage_tags",
    ),
    "full": (
        "change_info", "post_messages", "edit_messages",
        "delete_messages", "restrict_members", "invite_users",
        "pin_messages", "promote_members", "manage_video_chats",
        "anonymous", "manage_chat", "manage_topics",
        "manage_tags",
    ),
}

_PAYLOAD_PREFIX = "g1"
_PAYLOAD_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def encode_startgroup_payload(payload: dict[str, Any] | None) -> str:
    """Encode an add-the-bot payload for ``?startgroup=``.

    Telegram start parameters allow ``A-Z a-z 0-9 _ -`` up to 64
    chars; the payload is ``g1`` + base64url(compact JSON) with
    short keys. Oversized payloads shed optional fields rather
    than truncating mid-JSON (a truncated payload would decode
    to garbage attribution)."""
    data = dict(payload or {})
    compact = {
        key: str(data[src])[:32]
        for key, src in (("r", "ref"), ("s", "source"),
                         ("p", "preset"), ("g", "group"))
        if str(data.get(src) or "").strip()
    }
    # Any other caller fields ride along under their own names,
    # stringified, until the budget is spent.
    for key, value in data.items():
        if key in ("ref", "source", "preset", "group"):
            continue
        compact[str(key)[:8]] = str(value)[:32]
    while compact:
        raw = json.dumps(compact, separators=(",", ":"),
                         sort_keys=True).encode("utf-8")
        encoded = _PAYLOAD_PREFIX + base64.urlsafe_b64encode(
            raw).decode().rstrip("=")
        if len(encoded) <= 64:
            return encoded
        # Shed the longest value and retry — attribution core
        # (ref/source) is short and survives longest.
        longest = max(compact, key=lambda k: len(compact[k]))
        del compact[longest]
    return _PAYLOAD_PREFIX


def decode_startgroup_payload(text: Any) -> dict[str, Any] | None:
    """Decode a ``startgroup`` payload back to its fields.

    Returns ``{ref, source, preset, group, ...}`` (only the fields
    present), ``{}`` for a bare marker, or None when the text is
    not one of ours — a foreign start parameter is never
    misread as attribution."""
    raw = str(text or "").strip()
    if not raw or not _PAYLOAD_RE.match(raw):
        return None
    if raw == _PAYLOAD_PREFIX:
        return {}
    if not raw.startswith(_PAYLOAD_PREFIX):
        return None
    body = raw[len(_PAYLOAD_PREFIX):]
    try:
        padded = body + "=" * (-len(body) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode())
        data = json.loads(decoded.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    out: dict[str, Any] = {}
    for short, full in (("r", "ref"), ("s", "source"),
                        ("p", "preset"), ("g", "group")):
        if data.get(short):
            out[full] = str(data[short])
    for key, value in data.items():
        if key not in ("r", "s", "p", "g"):
            out[str(key)] = str(value)
    return out


def addbot_link(
    bot_username: str,
    *,
    preset: str = "recommended",
    ref: str = "",
    source: str = "",
    group: str = "",
) -> str:
    """A Telegram add-the-bot link: pick a group, rights pre-ticked.

    ``https://t.me/<bot>?startgroup=<payload>&admin=<rights>``.
    The payload carries the preset plus optional referral/source
    attribution for whoever shared the link. An unknown preset
    falls back to ``recommended`` — a bad setting must not mint a
    rights-less or rights-everything link by accident."""
    user = str(bot_username or "").strip().lstrip("@")
    if not user:
        return ""
    preset = str(preset or "").strip().lower()
    if preset not in ADMIN_RIGHTS_PRESETS:
        preset = "recommended"
    payload = encode_startgroup_payload(
        {"preset": preset, "ref": ref, "source": source,
         "group": group})
    rights = "+".join(ADMIN_RIGHTS_PRESETS[preset])
    return (f"https://t.me/{user}?startgroup={payload}"
            f"&admin={rights}")


def addbot_links(
    bot_username: str,
    *,
    ref: str = "",
    source: str = "",
) -> dict[str, str]:
    """All three preset links, for a picker surface."""
    return {preset: addbot_link(bot_username, preset=preset,
                                 ref=ref, source=source)
            for preset in ADMIN_RIGHTS_PRESETS}
