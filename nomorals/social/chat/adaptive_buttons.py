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

import re
from typing import Any

from .action_footers import infer_output_kind, is_tool_result
from .expression import button_label
from .tgbot_buttons import (HOME_BUTTON, buttons_for_text,
                            check_callback_data, grid_layout)
from .failures import record_failure

__all__ = ["adaptive_buttons_for", "OUTPUT_KINDS", "HOME_BUTTON",
           "infer_output_kind"]

#: The output kinds the dispatcher below routes — the enumerable
#: registry the surface manifest's drift test compares against
#: (Living Chat P1): a new kind handled here without a manifest
#: update fails by name.
OUTPUT_KINDS = frozenset({
    "pulse", "pulse_stories", "scheduled", "search", "game", "memory",
    "music-ask", "command", "tool", "motivation",
    # Wide rollout (feat/inline-buttons-wide): every Notifier push
    # kind earns a strip, not just pulse/motivation/scheduled.
    "briefing", "watcher", "mission", "finance", "health", "research",
    "trading", "system", "partner", "media",
    # Contextual rollout (feat/inline-buttons-wide, step 2): the
    # producer kinds that used to arrive buttonless, each with its
    # own family strip. The surface manifest's members must match
    # this set exactly (drift test, Living Chat P1).
    "monitor", "task", "workflow", "travel", "update",
    # Gapfix round (feat/inline-buttons-wide, step 3): the producer
    # kinds the census found unmapped, each with a strip of its own
    # — a proposal's Show/Approve/Deny, a commitment's due list.
    "proposal", "commitment",
    # Browser standalone round: /browser replies earn the browser
    # family strip (status/caps/engines/sessions/proxies/devon).
    "browser",
    # Legal standalone round: obligation/regulatory tick pushes
    # (kind "legal") earn the legal family's strip.
    "legal",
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


#: A symbol-like target: an uppercase asset code (``BTC``,
#: ``BTCUSDT``, ``EURUSD``). A lowercase word is a budget category
#: (``food``) or a bill name, not an asset — it must never earn a
#: "Quote food" button.
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,12}$")


def _meta(payload: dict[str, Any] | None, *keys: str) -> str:
    """The first non-empty payload value under any of ``keys``."""
    if not isinstance(payload, dict):
        return ""
    for key in keys:
        value = payload.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _looks_like_symbol(value: str) -> bool:
    """True when ``value`` is an asset code a finance verb can open."""
    return bool(value) and bool(_SYMBOL_RE.match(value.strip()))


def _with_home(rows: Keyboard | None) -> Keyboard | None:
    """Append the Home row — every pushed screen gets a way back to
    its parent, so no tap ever strands the user on a random page.
    ``menu`` is the product's home base (the command menu); on
    WhatsApp the extra button degrades to the list form, never a
    dropped action."""
    if not rows:
        return None
    rows = [list(row) for row in rows if row]
    if not rows:
        return None
    if not any(data == "menu" for _label, data in
               (btn for row in rows for btn in row)):
        rows.append([HOME_BUTTON])
    return rows


def _nav_rows(pairs: list[tuple[str, str]]) -> Keyboard | None:
    """One strip for a push kind: real routable commands only, plus
    the Home row.

    Push publishers carry no payload (they publish kind/title/body),
    so these strips are the kind's own next actions — sibling views
    and the acts that follow from THIS output — never a generic
    strip. Kept to three buttons plus Home so WhatsApp renders them
    natively where it can (its bridges cap native quick-replies at
    three; more forces the list form, which still lands every
    action). A button whose payload exceeds the budget is
    dropped, never truncated.
    """
    rows = [_row(*pairs[i:i + 2]) for i in range(0, len(pairs), 2)]
    rows = [r for r in rows if r]
    if not rows:
        return None
    return _with_home(grid_layout(rows))


def _briefing_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a briefing push: THIS briefing's own next acts.

    The push meta carries the briefing's date (its address — one
    briefing per day) and id, threaded by the publisher in
    :mod:`nomorals.agents.morning_briefing`. Open re-renders that
    briefing (and marks it read — opening IS reading it); Mark read
    dismisses it from the unread list without opening it. News is
    the family's own next view. Without a date/id the strip falls
    back to the family's News/Digest — never another briefing's
    buttons.
    """
    ref = _meta(payload, "date", "briefing_id", "id")
    if ref:
        return _nav_rows([
            ("📖 Open", f"briefing open {ref}"),
            ("✓ Mark read", f"briefing read {ref}"),
            ("🗞 News", "news"),
        ])
    return _nav_rows([
        ("🗞 News", "news"),
        ("📋 Digest", "digest"),
    ])


def _watcher_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a watcher alert push: actions on THAT watcher.

    The payload carries the watcher that fired (threaded by the
    publisher in :mod:`nomorals.agents.watchers`): Pause stops its
    checks, Resume restarts a paused one — the push's own notice
    says which state it is in (a flap-paused watcher arrives with
    ``notice == "paused"`` and earns Resume; a live hit earns
    Pause). Recall searches for THAT watcher by name, so the tap
    lands on its own history, never a random screen. Watcher ids
    are ``w`` + 12 hex chars: ``watcher pause w…`` is 27 bytes,
    inside the 47-byte budget. Without an id the strip falls back
    to the family's Status/Jobs — never another watcher's buttons.
    """
    wid = _meta(payload, "watcher_id", "id")
    name = _meta(payload, "watcher_name", "name")
    notice = _meta(payload, "notice").lower()
    if wid:
        pairs: list[tuple[str, str]] = []
        if notice == "paused":
            pairs.append(("▶ Resume", f"watcher resume {wid}"))
        else:
            pairs.append(("⏸ Pause", f"watcher pause {wid}"))
        if name:
            pairs.append((f"🔍 Recall {name[:24]}",
                          f"recall {name[:30]}"))
        pairs.append(("🗓 Jobs", "schedule list"))
        return _nav_rows(pairs)
    if name:
        return _nav_rows([
            (f"🔍 Recall {name[:24]}", f"recall {name[:30]}"),
            ("🗓 Jobs", "schedule list"),
        ])
    return _nav_rows([
        ("📊 Status", "status"),
        ("🗓 Jobs", "schedule list"),
    ])


def _mission_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a mission push: actions on THAT mission.

    The payload carries the mission that fired (threaded by
    :mod:`nomorals.missions.progress` and the runner escalation);
    Status / Results open that mission by id, and the third action
    follows its state — Resume for a stalled one, Retry for a
    failed one, Pause for a live one, nothing for a terminal one
    (its results ARE the next step). Mission ids are 26-char
    ULIDs: ``mission status <id>`` is 41 bytes, inside the
    47-byte budget. Without an id the strip falls back to the
    family's list/status — never another mission's buttons.
    """
    mid = _meta(payload, "mission_id", "id", "mission")
    if not mid:
        return _nav_rows([
            ("📋 Missions", "mission list"),
            ("📊 Mission status", "mission status"),
        ])
    status = _meta(payload, "status").lower()
    pairs: list[tuple[str, str]] = [
        ("📊 Status", f"mission status {mid}"),
        ("📄 Results", f"mission results {mid}"),
    ]
    if status in ("stalled", "paused"):
        pairs.append(("▶ Resume", f"mission resume {mid}"))
    elif status == "failed":
        pairs.append(("🔁 Retry", f"mission retry {mid}"))
    elif status not in ("done", "cancelled", "canceled", "complete",
                        "completed"):
        pairs.append(("⏸ Pause", f"mission pause {mid}"))
    return _nav_rows(pairs)


def _finance_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a finance push: actions on THAT asset.

    A price/pct/fx alert carries its symbol (threaded by the
    publisher, or derived from the alert title by the Notifier);
    Quote / Signal open that symbol in the finance brain, Alerts
    lists the alerts that fired it. A budget/bill alert's target
    is a category, not an asset — it earns the family strip, never
    a "Quote food" button.
    """
    symbol = _meta(payload, "symbol", "target")
    kind = _meta(payload, "alert_kind", "kind").lower()
    price_like = (not kind or kind in (
        "price_above", "price_below", "pct_change", "fx_rate",
        "price", "above", "below"))
    if symbol and price_like and _looks_like_symbol(symbol):
        return _nav_rows([
            (f"📈 Quote {symbol}", f"finance quote {symbol}"),
            (f"📊 Signal {symbol}", f"finance signal {symbol}"),
            ("🔔 Alerts", "alert"),
        ])
    return _nav_rows([
        ("💰 Finance", "finance"),
        ("🔔 Alerts", "alert"),
    ])


#: Health-drift signal kind → the button that opens THAT metric.
#: The callback is the existing ``/health`` verb that answers for
#: the metric: ``ask`` takes a natural question and its intent
#: parser routes sleep / hrv / activity words to the right answer;
#: mood has no coach intent (it lives in the timeline log), so a
#: mood signal opens the mood↔sleep patterns view instead.
_HEALTH_METRIC_BUTTONS: dict[str, tuple[str, str]] = {
    "sleep_debt": ("😴 Sleep", "health ask sleep"),
    "sleep_decline": ("😴 Sleep", "health ask sleep"),
    "chronic_sleep_debt": ("😴 Sleep", "health ask sleep"),
    "hrv_decline": ("💓 Recovery", "health ask hrv"),
    "activity_drop": ("🏃 Activity", "health ask activity"),
    "mood_drop": ("🙂 Mood", "health patterns"),
    "chronic_mood_slide": ("🙂 Mood", "health patterns"),
}


def _health_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a health-drift push: open the metric that drifted.

    The payload carries the drift's headline signal kind (threaded
    by the publisher in :mod:`nomorals.health.drift`, or derived
    from the push body by the Notifier for redelivered rows): the
    first button opens THAT metric — sleep, recovery (HRV),
    activity, or mood — and Health / Readiness stay the family's
    own views. Without a metric the strip stays the family's, plus
    Home.
    """
    metric = _meta(payload, "metric", "kind").lower()
    metric_btn = _HEALTH_METRIC_BUTTONS.get(metric)
    if metric_btn is not None:
        return _nav_rows([
            metric_btn,
            ("❤️ Health", "health"),
            ("💪 Readiness", "health readiness"),
        ])
    return _nav_rows([
        ("❤️ Health", "health"),
        ("💪 Readiness", "health readiness"),
    ])


def _research_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a research push: deepen / save THAT topic.

    The topic rides the payload (threaded by the researcher) or
    the push title (derived by the Notifier); Deep research
    re-runs it deeper, Save files it. Without a topic the strip
    is the reading room's — never a deep-research of nothing.
    """
    topic = _meta(payload, "topic", "query")
    if topic:
        short = topic[:30]
        return _nav_rows([
            ("🔬 Deep research", f"searchdeep {short}"),
            ("💾 Save", f"remember {short}"),
        ])
    return _nav_rows([
        ("📖 Wisdom", "wisdom"),
        ("📚 Book", "book"),
    ])


def _trading_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a trading-signal push: actions on THAT symbol —
    or THAT game for a bet-desk call. Without either, the finance
    family strip, never a quote of nothing."""
    symbol = _meta(payload, "symbol")
    if symbol and _looks_like_symbol(symbol):
        return _nav_rows([
            (f"📈 Quote {symbol}", f"finance quote {symbol}"),
            (f"📊 Signal {symbol}", f"finance signal {symbol}"),
        ])
    game = _meta(payload, "game")
    if game:
        return _nav_rows([
            ("🎮 Games", "game list"),
            ("📊 Status", "status"),
        ])
    return _nav_rows([
        ("💰 Finance", "finance"),
        ("📊 Status", "status"),
    ])


def _system_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a system push (monitor / trial / workflow /
    backup / swarm): status and the job list."""
    return _nav_rows([
        ("📊 Status", "status"),
        ("🗓 Jobs", "schedule list"),
    ])


def _update_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a self-update push: the update itself, then
    status. The recovery notice is about THIS update — the Update
    button re-opens it, never a random screen."""
    return _nav_rows([
        ("🔄 Update", "update"),
        ("📊 Status", "status"),
    ])


def _proposal_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for an upgrade-proposal push: decide THAT proposal.

    The payload carries the proposal's id (threaded by the
    publisher in :mod:`nomorals.agents.upgrade_queue`) and whether
    it is already decided: a live one earns Show / Approve / Deny
    through the unified ``/proposals`` queue (the same verbs the
    pulse list uses), a decided one earns Show only — Approve/Deny
    on a decided proposal would fail honestly on tap, which is a
    dead-end button, not an action. Upgrade pids are ``upg_`` + a
    26-char ULID: ``proposals show upg_…`` is 45 bytes, inside the
    47-byte budget (the short ``/approve`` / ``/deny`` verbs exist
    for exactly this reason). Without an id the strip is the
    proposals list — never another proposal's buttons.
    """
    pid = _meta(payload, "proposal_id", "id", "proposal")
    if not pid:
        return _nav_rows([
            ("📋 Proposals", "proposals"),
            ("📊 Status", "status"),
        ])
    decided = False
    if isinstance(payload, dict):
        decided = bool(payload.get("decided"))
    show = (f"🔍 {pid}"[:28], f"proposals show {pid}")
    if decided:
        return _nav_rows([
            show,
            ("📋 Proposals", "proposals"),
        ])
    return _nav_rows([
        show,
        ("✅ Approve", f"approve {pid}"),
        ("⛔ Deny", f"deny {pid}"),
    ])


def _commitment_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a due-commitment nudge: the commitments that are
    due, and status. The nudge names the commitment in its title,
    but no per-commitment open takes its text — the due list IS the
    family's view of it, never a guessed id."""
    return _nav_rows([
        ("📋 Due", "commitments due"),
        ("📊 Status", "status"),
    ])


def _legal_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a legal push (obligation/regulatory tick): the
    legal status view that shows both watch jobs, the portfolio,
    and the regulatory watch — the family the push came from."""
    return _nav_rows([
        ("⚖️ Legal status", "legal status"),
        ("📁 Portfolio", "legal portfolio"),
        ("📰 Regwatch", "regwatch"),
    ])


def _partner_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a partner push: the partner's goals and the
    briefing."""
    return _nav_rows([
        ("🎯 Goals", "goals"),
        ("📋 Digest", "digest"),
    ])


def _media_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a media push (reading / story): Read / Continue
    THAT story by slug, or the library when no slug rode along."""
    slug = _meta(payload, "slug")
    if slug:
        return _nav_rows([
            ("📖 Read", f"novel read {slug}"),
            ("▶ Continue", f"novel continue {slug}"),
        ])
    return _nav_rows([
        ("📚 Book", "book"),
        ("📖 Wisdom", "wisdom"),
    ])


def _monitor_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a monitor push (page-change alert): the monitor
    list that owns the target, and status. No ``rm`` button rides
    an alert — a destructive act never hides one tap from a
    notification."""
    return _nav_rows([
        ("📡 Monitors", "monitor list"),
        ("📊 Status", "status"),
    ])


def _task_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a task push: the task list and status."""
    return _nav_rows([
        ("📋 Task list", "task list"),
        ("📊 Status", "status"),
    ])


def _workflow_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a workflow push: Run / Status on THAT workflow
    by id, or the workflow list when no id rode along."""
    wid = _meta(payload, "workflow_id", "id", "workflow")
    if wid:
        return _nav_rows([
            ("▶ Run", f"workflow run {wid}"),
            ("📊 Status", f"workflow status {wid}"),
        ])
    return _nav_rows([
        ("📋 Workflows", "workflow list"),
        ("📊 Status", "status"),
    ])


def _travel_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a travel push (flight tracking / airport
    refresh): the flight view and status."""
    return _nav_rows([
        ("✈️ Flights", "flight"),
        ("📊 Status", "status"),
    ])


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
        return _with_home(grid_layout([r for r in rows if r]))
    if not job or ok is not False:
        return None
    rows = [
        _row((button_label("jobs", "Jobs"), "schedule list"), (button_label("status", "Status"), "schedule status")),
        _row((button_label("rerun", "Re-run"), f"schedule run {job}")),
    ]
    return _with_home(grid_layout([r for r in rows if r]))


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
    return _with_home(grid_layout([r for r in rows if r]))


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
    return _with_home(rows) if rows else None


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
    return _with_home(grid_layout([row])) if row else None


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
    return _with_home(grid_layout([r for r in rows if r]))


def _game_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """Buttons for a game output: actions for THAT game.

    A payload that declares its own ``actions`` — a list of
    (label, callback) pairs — renders those, two per row: the
    message's action list drives the keyboard, so any game message
    can carry its own actions (a skill-learned message its
    Upgrade / Cast / Title / My-skills; a fight result its
    rematch).  A declared action whose callback exceeds the
    budget is dropped, never truncated; when actions were
    declared but none survive, this handler returns None — the
    dispatcher then falls through to the content patterns and,
    when they match nothing either, to the game family's own
    navigation (never a rematch strip: falling back to one would
    paste the wrong actions on a message that is not a fight).
    A payload with no actions declares nothing either — the
    generic Rematch / Next / Leaderboard strip is gone (it
    stamped "Rematch skill" on a skill learn and "Rematch
    profile" on a profile, actions that mean nothing there):
    the caller returns None and the dispatcher falls through to
    the content patterns, which know a settle from a profile.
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
                return _with_home(grid_layout(rows))
            return None
    return None


def _game_family_buttons(payload: dict[str, Any] | None) -> Keyboard | None:
    """The game family's own navigation, for a game output whose
    text matches no settle/result pattern and declares no actions:
    the game list, the leaderboard, and Home. An arena-research
    push (payload ``{"game": "arena"}``) earns the arena's own
    strip instead — Arena / Proposals / Home — because its next
    step is the arena's proposals, not a generic leaderboard.
    Never None: a game-kind output always has a family to walk
    back to."""
    game = _meta(payload, "game").lower()
    if game == "arena":
        return _nav_rows([
            ("🏟️ Arena", "arena"),
            ("📋 Proposals", "proposals"),
        ])
    return _nav_rows([
        ("🎮 Games", "game list"),
        ("🏆 Leaderboard", "game leaderboard"),
    ])


def _music_ask_buttons() -> Keyboard | None:
    """Buttons for the music voice-note ask: Find vs Create.

    Both callbacks are real routable commands (``/musicnote find`` /
    ``/musicnote create``) — the pending clip lives in the per-chat
    store, so the callbacks need no payload and stay well inside the
    47-byte budget.
    """
    row = _row((button_label("search", "Find this music"), "musicnote find"),
               (button_label("music", "Create a song"), "musicnote create"))
    return _with_home(grid_layout([row])) if row else None


def _browser_buttons() -> Keyboard | None:
    """Buttons for a browser output: the browser family's own verbs.

    Every payload is a real ``/browser`` subcommand (owner-gated in
    the handler, like the output that carried them)."""
    rows = [
        _row((button_label("status", "Status"), "browser status"),
             (button_label("browser", "Engines"), "browser engines"),
             (button_label("browser", "Caps"), "browser caps")),
        _row((button_label("browser", "Sessions"), "browser sessions"),
             (button_label("proxy", "Proxies"), "browser proxies"),
             (button_label("browser", "Devon"), "browser devon")),
    ]
    return _with_home(grid_layout([r for r in rows if r]))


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
             (button_label("memories", "Tombstones"), "memories tombstones")),
    ]
    # Home rides via _with_home (data "menu") — every pushed screen
    # needs the global Home path; the explicit "memories" Home button
    # the memory-system merge carried would strand the menu check.
    return _with_home(grid_layout([r for r in rows if r]))


#: Tool-result marker → the family strip that output earns when
#: it arrived kindless. Only markers that name a family map;
#: generic markers (✅ / "Result:" / "completed") earn nothing —
#: a bare tool result has no generic action worth a button (F1).
_TOOL_FAMILY_MARKERS: tuple[tuple[tuple[str, ...], list[tuple[str, str]]], ...] = (
    (("🏆", "points and coins credited", "The House wins"),
     [("🏆 Leaderboard", "game leaderboard"),
      ("🎮 Games", "game list")]),
    (("🎮", "modes & mastery"),
     [("🎮 Games", "game list"),
      ("🏆 Leaderboard", "game leaderboard")]),
    (("📊", "commands probed"),
     [("📊 Status", "status")]),
    (("📋",),
     [("📋 Digest", "digest")]),
)


def _tool_result_buttons(text: str) -> Keyboard | None:
    """Buttons for a kindless output inferred to be a tool result:
    the family its own markers name, or None when they name none."""
    if not is_tool_result(text):
        return None
    for markers, pairs in _TOOL_FAMILY_MARKERS:
        if any(marker in text for marker in markers):
            return _nav_rows(pairs)
    return None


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
    ``"command"`` / ``"tool"`` / ``"briefing"`` / ``"watcher"`` /
    ``"mission"`` / ``"finance"`` / ``"health"`` / ``"research"`` /
    ``"trading"`` / ``"system"`` / ``"partner"`` / ``"media"`` /
    ``"monitor"`` / ``"task"`` / ``"workflow"`` / ``"travel"`` /
    ``"update"`` / ``"proposal"`` / ``"commitment"``) with ``payload``
    its structured content. The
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
    # Wave 17: a usage error carries declared actions only —
    # checked before every kind handler and text pattern, so no
    # strip is ever derived from error prose (and a search-kind
    # output with no query cannot fall through to prose mining).
    try:
        from .control import usage_error_from_text

        usage_error = usage_error_from_text(text)
    except Exception:  # noqa: BLE001 - derivation never breaks a send
        usage_error = None
    if usage_error is not None:
        rows = usage_error.buttons()
        return _with_home(rows) if rows else None
    kind = (output_kind or "").strip().lower()
    if kind == "pulse":
        return _pulse_buttons(payload)
    if kind == "pulse_stories":
        return _pulse_stories_buttons(payload)
    if kind == "scheduled":
        return _scheduled_buttons(payload)
    if kind == "briefing":
        return _briefing_buttons(payload)
    if kind == "watcher":
        return _watcher_buttons(payload)
    if kind == "mission":
        return _mission_buttons(payload)
    if kind == "finance":
        return _finance_buttons(payload)
    if kind == "health":
        return _health_buttons(payload)
    if kind == "research":
        return _research_buttons(payload)
    if kind == "trading":
        return _trading_buttons(payload)
    if kind == "system":
        return _system_buttons(payload)
    if kind == "partner":
        return _partner_buttons(payload)
    if kind == "media":
        return _media_buttons(payload)
    if kind == "monitor":
        return _monitor_buttons(payload)
    if kind == "task":
        return _task_buttons(payload)
    if kind == "workflow":
        return _workflow_buttons(payload)
    if kind == "travel":
        return _travel_buttons(payload)
    if kind == "update":
        return _update_buttons(payload)
    if kind == "proposal":
        return _proposal_buttons(payload)
    if kind == "commitment":
        return _commitment_buttons(payload)
    if kind == "legal":
        return _legal_buttons(payload)
    if kind == "motivation":
        return _motivation_buttons(payload)
    if kind == "search":
        return _search_buttons(payload)
    if kind == "game":
        # The game handler returns None when the payload declares
        # no actions — fall through to the content patterns below
        # (a settle's rematch, a start's Join) instead of
        # returning None here: None from a kind handler means
        # "no kind keyboard", not "no buttons at all". When the
        # patterns match nothing either, the game family's own
        # navigation answers — a game-kind output never ships
        # buttonless, and never inherits another screen's strip.
        kb = _game_buttons(payload)
        if kb:
            return kb
        try:
            kb = buttons_for_text(text or "")
        except Exception as exc:  # noqa: BLE001 - button derivation never breaks a send
            record_failure('adaptive_buttons.adaptive_buttons_for', exc)
            kb = None
        if kb:
            return _with_home(kb)
        return _game_family_buttons(payload)
    if kind == "memory":
        return _memory_buttons()
    if kind == "browser":
        return _browser_buttons()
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
    # stale. When no pattern matches, infer the kind from the text
    # (action_footers.is_tool_result): a tool result whose markers
    # name a family earns that family's strip; plain chat and
    # generic tool results ship no buttons — an origin command
    # alone never earns one.
    try:
        kb = buttons_for_text(text or "")
    except Exception as exc:  # noqa: BLE001 - button derivation never breaks a send
        record_failure('adaptive_buttons.adaptive_buttons_for', exc)
        kb = None
    if kb:
        return kb
    if infer_output_kind(text or "") == "tool":
        return _tool_result_buttons(text or "")
    return None
