"""Adaptive inline buttons for outputs — derived from the output, never stale.

The old system attached the SAME static footer (Retry / Expand / Next)
to every tool result, keyed off the last inbound ``/command`` in the
chat. A scheduled push (e.g. memory-consolidation) therefore got
Retry = re-run whatever the owner last typed, Expand = help for that
unrelated command, Next = the catalog — stale filler on every message.

The rule now: buttons come from the OUTPUT — its kind + its content —
never from the last inbound command. The caller that builds an output
passes ``output_kind`` + ``payload``; this module returns the actions
relevant to THAT output, each a real routable command (verified by
test against ``CONTROL_COMMANDS``). When no action is relevant it
returns None — never stale filler buttons.

Callback budget: Telegram caps ``callback_data`` at 64 bytes and the
adapter's HMAC signature adds 17, so payloads stay at or under 47
bytes. A button whose payload exceeds the budget is OMITTED, never
sent truncated (a truncated query would run the wrong query).

This module never raises.
"""

from __future__ import annotations

from typing import Any

from .expression import button_label
from .tgbot_buttons import (buttons_for_text, check_callback_data,
                            grid_layout)
from .failures import record_failure

__all__ = ["adaptive_buttons_for", "OUTPUT_KINDS"]

#: The output kinds the dispatcher below routes — the enumerable
#: registry the surface manifest's drift test compares against
#: (Living Chat P1): a new kind handled here without a manifest
#: update fails by name.
OUTPUT_KINDS = frozenset({
    "pulse", "pulse_stories", "scheduled", "search", "game", "memory",
    "music-ask", "command", "tool", "motivation",
})

# Button = (label, callback_data). Rows are lists of buttons.
Button = tuple[str, str]
Keyboard = list[list[Button]]


def _btn(label: str, data: str) -> Button | None:
    """One button, or None when its payload exceeds the callback budget.

    The label stays exactly as authored — color rides the real
    platform style (Telegram Bot API 9.4 ``style``, derived from
    the callback's action verb by :func:`design.button_style` in
    the adapter), never an emoji marker in the label (owner
    correction, 2026-12-06)."""
    try:
        check_callback_data(data)
    except ValueError:
        return None
    return (str(label), data)


def _row(*pairs: tuple[str, str]) -> list[Button]:
    """One row, dropping over-budget entries."""
    row: list[Button] = []
    for label, data in pairs:
        btn = _btn(label, data)
        if btn is not None:
            row.append(btn)
    return row


def _scheduled_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a scheduled-job push: actions about THAT job's content.

    The generic Jobs / Status / Re-run strip is the content's action
    ONLY on a failed run (Re-run re-runs the job that just failed).
    A successful run whose content carries no action ships NO buttons
    — a strip under a day-derivation "nothing was told" message is
    filler, not a buttons system (owner law, 2026-11-11).  Jobs whose
    content has its own actions keep them: memory-consolidation's
    Recall / Memories.  Jobs whose report Doc carries actions
    (trendops Apply) never reach here — the Notifier renders Doc
    actions instead of adaptive buttons.
    """
    job = ""
    ok = None
    if isinstance(payload, dict):
        job = str(payload.get("job") or "").strip()
        ok = payload.get("ok")
    if job == "memory-consolidation":
        rows = [
            _row((button_label("recall", "Recall"), "recall"), (button_label("memories", "Memories"), "memories")),
            _row((button_label("jobs", "Jobs"), "schedule list"),
                 (button_label("rerun", "Re-run"), "schedule run memory-consolidation")),
        ]
        return grid_layout([r for r in rows if r])
    if not job or ok is not False:
        return None
    rows = [
        _row((button_label("jobs", "Jobs"), "schedule list"), (button_label("status", "Status"), "schedule status")),
        _row((button_label("rerun", "Re-run"), f"schedule run {job}")),
    ]
    return grid_layout([r for r in rows if r])


def _motivation_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a motivation push: the piece's own next actions.

    "Another one" forces a fresh piece now (the same window's run,
    through the routable ``motivation now`` control command); "Read
    more" opens the reading room the piece came from; "History"
    lists what she has served. No payload is needed — the strip is
    the piece's, not the run's — so a bare kind still earns it.
    """
    rows = [
        _row((button_label("rerun", "Another one"), "motivation now"),
             ("📖 Read more", "wisdom")),
        _row(("🕰 History", "motivation history")),
    ]
    return grid_layout([r for r in rows if r])


def _pulse_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Decision buttons for a pulse briefing's pending proposals.

    One authored row per proposal — [Show, Approve, Deny] — routed
    through the real proposal-decision verbs (the same shape
    ``/proposals`` lists).  The rows are returned as authored and
    are NOT reflowed by :func:`grid_layout`: the triple is one
    proposal's three verbs, and reflow would pair one proposal's
    Deny with the next proposal's Show, misattributing the decision.
    A proposal whose id would push any callback over the 47-byte
    budget loses that button, never a truncated one.
    """
    if not isinstance(payload, dict):
        return None
    proposals = payload.get("proposals") or []
    rows: Keyboard = []
    for pid in proposals:
        pid = str(pid or "").strip()
        if not pid:
            continue
        row = _row((f"🔍 {pid}", f"proposals show {pid}"),
                   ("✅ Approve", f"approve {pid}"),
                   ("⛔ Deny", f"deny {pid}"))
        if row:
            rows.append(row)
    return rows or None


def _pulse_stories_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Pager buttons for a briefing's story list (the paging law):
    Next/Prev over the delivered list's pages, riding the routable
    ``pulse stories <batch> <n>`` command — derived from THIS
    delivery's batch, never inherited from an earlier output."""
    if not isinstance(payload, dict):
        return None
    batch = str(payload.get("batch") or "").strip()
    try:
        page = int(payload.get("page") or 1)
        pages = int(payload.get("pages") or 1)
    except (TypeError, ValueError):
        return None
    if not batch or pages <= 1:
        return None
    pairs: list[tuple[str, str]] = []
    if page > 1:
        pairs.append(("◀ Prev", f"pulse stories {batch} {page - 1}"))
    if page < pages:
        pairs.append(("Next ▶", f"pulse stories {batch} {page + 1}"))
    row = _row(*pairs)
    return grid_layout([row] if row else None)


def _search_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a search result: save / deepen / re-run THAT query."""
    query = ""
    if isinstance(payload, dict):
        query = str(payload.get("query") or "").strip()
    if not query:
        return None
    rows = [
        _row((button_label("save", "Save query"), f"remember {query}"),
             (button_label("research", "Deep research"), f"searchdeep {query}")),
        _row((button_label("rerun", "Search again"), f"search {query}")),
    ]
    return grid_layout([r for r in rows if r])


def _game_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a game output: actions for THAT game.

    A payload that declares its own ``actions`` — a list of
    (label, callback) pairs — renders those, two per row: the
    message's action list drives the keyboard, so any game message
    can carry its own actions (a skill-learned message its
    Upgrade / Cast / Title / My-skills; a fight result its
    rematch).  A declared action whose callback exceeds the
    budget is dropped, never truncated; when actions were
    declared but none survive, the reply ships NO buttons —
    falling back to the rematch strip would paste the wrong
    actions on a message that is not a fight.  A payload with
    no actions declares nothing either — the generic
    Rematch / Next / Leaderboard strip is gone (it stamped
    "Rematch skill" on a skill learn and "Rematch profile" on
    a profile, actions that mean nothing there): the caller
    returns None and the dispatcher falls through to the
    content patterns, which know a settle from a profile.
    """
    if isinstance(payload, dict):
        declared = payload.get("actions") or None
        if declared:
            pairs: list[tuple[str, str]] = []
            for item in declared:
                try:
                    label, data = item
                except (TypeError, ValueError):
                    continue
                pairs.append((str(label), str(data)))
            rows = [_row(*pairs[i:i + 2])
                    for i in range(0, len(pairs), 2)]
            rows = [r for r in rows if r]
            if rows:
                return grid_layout(rows)
            return None
    return None


def _music_ask_buttons() -> Keyboard | None:
    """Buttons for the music voice-note ask: Find vs Create.

    Both callbacks are real routable commands (``/musicnote find`` /
    ``/musicnote create``) — the pending clip lives in the per-chat
    store, so the callbacks need no payload and stay well inside the
    47-byte budget.
    """
    row = _row((button_label("search", "Find this music"), "musicnote find"),
               (button_label("music", "Create a song"), "musicnote create"))
    return grid_layout([row] if row else None)


def _memory_buttons() -> Keyboard | None:
    """Buttons for a memory output: the memory-system commands.

    NOTE: ``/memory`` is a GAME — memory-system actions are
    ``/recall`` / ``/memories`` / ``/forget``, never ``/memory``.
    """
    rows = [
        _row((button_label("recall", "Recall"), "recall"),
             (button_label("memories", "Dashboard"), "memories dashboard")),
        _row((button_label("memories", "Chats"), "memories chats"),
             (button_label("status", "Health"), "memories health"),
             (button_label("memories", "Tombstones"), "memories tombstones"),
             (button_label("home", "Home"), "memories")),
    ]
    return grid_layout([r for r in rows if r])


def adaptive_buttons_for(
    *,
    output_kind: str | None = None,
    payload: dict[str, Any] | None = None,
    origin_command: str = "",
    text: str = "",
) -> Keyboard | None:
    """Inline keyboard for an output, or None when nothing is relevant.

    ``output_kind`` is the output's kind (``"pulse"`` / ``"scheduled"``
    / ``"search"`` / ``"game"`` / ``"memory"`` / ``"music-ask"`` /
    ``"command"`` / ``"tool"``) with ``payload`` its structured content. The
    ``"command"`` / ``"tool"`` kinds are recognised — they short-circuit
    the content patterns — but earn NO keyboard: a bare command/tool
    result has no generic action worth a button, and the old retry-only
    strip (one bare "Retry" re-running the origin command) was filler
    (button audit F1, removed 2026-11-11). ``origin_command`` is the
    command that produced this output, when the caller knows it;
    it is accepted for caller compatibility and never derives buttons
    by itself — buttons come from the output (kind + content), never
    from the last inbound command. ``text`` is the output text, used
    for the content-pattern fallback (game results, play pick-lists,
    confirm prompts, …) when no kind is given.

    The kind handlers win over text patterns when they return a
    keyboard: a scheduled push whose text happens to mention a
    game gets job buttons, not game buttons. A kind handler
    returning None does NOT suppress the patterns — it falls
    through to them, so a game reply that declares no actions
    still earns the settle rematch when its text IS a settle.
    """
    kind = (output_kind or "").strip().lower()
    if kind == "pulse":
        return _pulse_buttons(payload)
    if kind == "pulse_stories":
        return _pulse_stories_buttons(payload)
    if kind == "scheduled":
        return _scheduled_buttons(payload)
    if kind == "motivation":
        return _motivation_buttons(payload)
    if kind == "search":
        return _search_buttons(payload)
    if kind == "game":
        # The game handler returns None when the payload declares
        # no actions — fall through to the content patterns below
        # (a settle's rematch, a start's Join) instead of
        # returning None here: None from a kind handler means
        # "no kind keyboard", not "no buttons at all".
        kb = _game_buttons(payload)
        if kb:
            return kb
    if kind == "memory":
        return _memory_buttons()
    if kind == "music-ask":
        return _music_ask_buttons()
    if kind in ("command", "tool"):
        # Recognised kinds with no kind keyboard of their own: a bare
        # command/tool result ships NO buttons rather than a filler
        # strip (button audit F1 — the retry-only origin fallback that
        # used to answer here is deleted, both reaches).
        return None

    # No kind: content-pattern fallback (game results, play pick-lists,
    # confirm prompts, …) — those patterns ARE content-derived, not
    # stale. When no pattern matches, the reply ships no buttons: an
    # origin command alone never earns one.
    try:
        kb = buttons_for_text(text or "")
    except Exception as exc:  # noqa: BLE001 - button derivation never breaks a send
        record_failure('adaptive_buttons.adaptive_buttons_for', exc)
        kb = None
    if kb:
        return kb
    return None
