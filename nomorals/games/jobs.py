"""Routine game jobs: the brain playing games on its own (C2).

One job so far — the daily invented-game challenge. The brain never
started a game, challenged a member, or posted a leaderboard on its
own: the only routine game jobs were the season tick
(``__season_tick__``) and, on group-games, the daily quiz tick
(``__daily_quiz_tick__``). This module adds the third, on the same
pattern: a routine tool job, registered by the coordinator in
``runtime.py`` next to the season tick and in ``tools/autonomy.py``
as ``__invented_game_challenge__`` (see the snippets in the
dead-things report — this module never touches those files).

The challenge: once a day Devon opens a table for an invented game
(A1 wiring — the design is in the engine roster, so the table opens
like any engine game) in every game-active group, and posts it.
Designs rotate deterministically by day-of-year, so the challenge
is a different invention each day and repeats only when the shelf
runs out. When the shelf is empty and the context carries a
``suggest`` callable, Devon invents one from a rotating theme
instead of skipping — the shelf grows, the challenge never stalls
on an empty shelf. No suggest and no designs → the tick skips
honestly and says so in its journal summary.

Challenges never interrupt a live table: a group with a live game
is skipped for that day. The host seat is Devon's own.
"""
from __future__ import annotations

import contextlib
import time
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

#: The scheduler job name and the autonomy tool it fires.
CHALLENGE_JOB = "invented game challenge"
CHALLENGE_TOOL = "__invented_game_challenge__"
#: Default cadence — the same "every 24h" the daily quiz uses.
CHALLENGE_SPEC = "every 24h"

#: Themes for the invent-when-empty path, rotated by day-of-year.
#: Short, open prompts — the designer's job is to make a GAME out
#: of the theme, not to repeat it back.
CHALLENGE_THEMES: tuple[str, ...] = (
    "a bidding game of bluff and luck",
    "a word game of hidden meanings",
    "a race of quick wits under a clock",
    "a deduction game of secret roles",
    "a memory game with a twist",
    "a building game where the table shares one resource",
)


def _default_challenge_sender(context: Any) -> Any:
    """``(chat_key, text) -> send result`` for the tick, or None.

    Wraps the group-rhythm gateway sender (the same one the daily
    quiz tick uses): the platform is parsed out of the chat key, so
    one sender covers every group. None when no gateway is bound —
    the tick then posts nothing and says so.
    """
    if context is None:
        return None
    try:
        from ..agents.group_rhythm import _default_sender
        from ..social.chat.base import ChatRef

        base = _default_sender(context)
        if base is None:
            return None

        def _send(chat_key: str, text: str) -> Any:
            ref = ChatRef.parse(chat_key)
            return base(ref.platform, ref, str(text))

        return _send
    except Exception:  # noqa: BLE001 - no gateway: no sends
        return None


def _challenge_engine(context: Any, engine: Any) -> Any:
    """The engine the challenge opens tables on — the caller's, or
    a fresh one bound to this context (its roster already carries
    the invented designs, A1)."""
    if engine is not None:
        return engine
    from .engine import GameEngine

    return GameEngine(context, send=lambda chat, text: None)


def run_invented_game_challenge_once(
        *, context: Any = None, engine: Any = None,
        send: Any = None, now: float | None = None,
        groups: list[str] | None = None,
        design_name: str = "") -> dict[str, Any]:
    """One invented-game challenge tick.

    Opens a table for one invented game in every game-active group
    and posts the table to the group. Returns a journal summary:
    ``{"ok", "design", "posted": [...], "skipped": [...],
    "reason"}`` — ``ok`` is False only when the tick could not run
    at all (no groups, no designs and nothing to invent with, no
    way to send); a day with nothing to post is still a successful
    tick with an honest reason, never a silent one.
    """
    now = now if now is not None else time.time()
    day = time.gmtime(now).tm_yday

    # ── the design: today's pick, or invent one ───────────────────
    from .invent import design_game, load_designs, save_design

    designs = sorted(load_designs(), key=lambda d: d.get("name", ""))
    design: dict[str, Any] | None = None
    if design_name:
        wanted = design_name.strip().lower()
        design = next((d for d in designs
                       if str(d.get("name", "")).lower() == wanted), None)
        if design is None:
            return {"ok": False, "design": design_name,
                    "posted": [], "skipped": [],
                    "reason": f"no invented game named {design_name!r}"}
    elif designs:
        design = designs[day % len(designs)]
    else:
        # empty shelf: invent from today's theme when the context
        # carries a brain to invent with; otherwise skip honestly.
        suggest = getattr(context, "suggest", None) if context else None
        if suggest is None:
            return {"ok": False, "design": "",
                    "posted": [], "skipped": [],
                    "reason": ("no invented games yet and no model to "
                               "invent one — invent one with the games "
                               "tool (action=invent) first")}
        theme = CHALLENGE_THEMES[day % len(CHALLENGE_THEMES)]
        try:
            design = design_game(theme, suggest, n_players=4)
        except RuntimeError as exc:
            return {"ok": False, "design": "", "posted": [],
                    "skipped": [], "reason": str(exc)}
        save_design(design)
        designs = [design]
    name = str(design.get("name", ""))
    title = str(design.get("title") or name)

    # ── the groups: the caller's, or every game-active group ──────
    if groups is None:
        from .tournaments_seasons import SeasonStore, seasons_root

        store = SeasonStore(root=seasons_root(context))
        groups = store.group_ids()
    if not groups:
        return {"ok": False, "design": name, "posted": [],
                "skipped": [],
                "reason": ("no game-active groups yet — play a group "
                           "game first and the challenge will find it")}

    # ── the send path ─────────────────────────────────────────────
    sender = send if send is not None else _default_challenge_sender(context)
    if sender is None:
        return {"ok": False, "design": name, "posted": [],
                "skipped": [],
                "reason": "no gateway bound — the challenge has nowhere to post"}

    # ── open a table per group, post it ───────────────────────────
    from .players import Player

    eng = _challenge_engine(context, engine)
    host = Player.from_sender("spine", "devon", "Devon")
    posted: list[str] = []
    skipped: list[str] = []
    for chat_key in groups:
        if eng.live(chat_key) is not None:
            skipped.append(chat_key)
            continue
        try:
            _room, msgs = eng.start(chat_key, name, host, kind="group")
        except Exception as exc:  # noqa: BLE001 - one group can't sink the day
            _log.warning("invented challenge: %s failed to open: %s",
                         chat_key, exc)
            skipped.append(chat_key)
            continue
        text = (f"🎲 today's invented-game challenge — **{title}**\n"
                + "\n".join(msgs))
        try:
            sender(chat_key, text)
        except Exception as exc:  # noqa: BLE001 - a failed post is a skip
            _log.warning("invented challenge: %s failed to post: %s",
                         chat_key, exc)
            skipped.append(chat_key)
            continue
        posted.append(chat_key)
    return {"ok": True, "design": name, "posted": posted,
            "skipped": skipped,
            "reason": (f"challenge posted to {len(posted)} group(s)"
                       + (f", {len(skipped)} skipped (live table or "
                          "failed post)" if skipped else ""))}


def ensure_invented_game_challenge_job(
        scheduler: Any, *, spec: str = CHALLENGE_SPEC) -> Any:
    """Register the durable daily invented-game challenge job.

    Idempotent — mirrors ``ensure_season_tick_job``: an existing
    job at the requested cadence is returned as-is, a stale one is
    replaced. Best-effort: never raises (a missing scheduler just
    means no scheduled challenge runs; the tick is still callable
    directly). The job is ``routine=True`` — runs journal with
    honesty (skipped/missed runs record ok=False) and never page.
    """
    if scheduler is None:
        return None
    try:
        for job in (scheduler.list_jobs() or []):
            name = job.get("name", "") if isinstance(job, dict) \
                else getattr(job, "name", "")
            if name == CHALLENGE_JOB:
                stored = job.get("spec", "") if isinstance(job, dict) \
                    else getattr(job, "spec", "")
                if str(stored or "") == spec:
                    return job
                with contextlib.suppress(Exception):
                    jid = job.get("id", "") if isinstance(job, dict) \
                        else getattr(job, "id", "")
                    scheduler.remove(jid)
                break
        return scheduler.add(CHALLENGE_JOB, spec, "tool",
                             {"tool": CHALLENGE_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
