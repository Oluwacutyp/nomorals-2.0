"""Inline keyboards and inline-query results for the Telegram BotFather bot.

This module is pure logic — no network, no Telegram imports — so it is
fully unit-testable. :class:`TelegramBotAdapter` calls into it:

* :func:`buttons_for_text` — contextual inline-keyboard buttons derived
  from an outgoing reply's text. The adapter attaches these when the
  caller did not pass explicit ``buttons``. Callback data is the command
  without the leading slash (``"game join"``); the adapter's
  ``_handle_callback`` re-adds the slash and routes it through the normal
  command pipeline (including the public-bot gate).
* :func:`inline_results_for` — ``answerInlineQuery`` result articles for
  ``@BotName <query>``. Tapping a result inserts the command text into
  the current chat; if the bot is present there it processes it normally.

Callback data budget: Telegram caps ``callback_data`` at 64 bytes and the
adapter's HMAC signature adds 17 (``|`` + 16 hex chars), so payloads must
stay at or under 47 bytes. :func:`check_callback_data` enforces this.
"""

from __future__ import annotations

from typing import Any

#: Max callback_data bytes Telegram accepts.
CALLBACK_DATA_LIMIT = 64
#: Bytes reserved for the "|" + 16-char HMAC signature.
_SIGNATURE_OVERHEAD = 17
#: Max payload bytes before signing.
CALLBACK_PAYLOAD_LIMIT = CALLBACK_DATA_LIMIT - _SIGNATURE_OVERHEAD


def check_callback_data(data: str) -> None:
    """Raise ValueError if *data* would exceed Telegram's callback budget."""
    if len(data.encode("utf-8")) > CALLBACK_PAYLOAD_LIMIT:
        raise ValueError(
            f"callback data too long ({len(data.encode('utf-8'))} bytes, "
            f"limit {CALLBACK_PAYLOAD_LIMIT}): {data!r}"
        )


# Button = (label, callback_data). Rows are lists of buttons.
Button = tuple[str, str]
Keyboard = list[list[Button]]

#: The Home button: every pushed screen's way back to its parent,
#: so no tap ever strands the user. ``menu`` is the product's home
#: base (the command menu — a live session with category
#: navigation), NOT ``home`` (the home digital twin: smart-home
#: state, a different screen entirely — a Home button that lands
#: there would be the exact random-page bug this layer exists to
#: kill). The adaptive layer appends this same button to every
#: push strip (see :mod:`.adaptive_buttons`).
HOME_BUTTON: Button = ("🏠 Home", "menu")


class ActionableMessage:
    """A text reply bundled with tappable action buttons.

    Handlers build one via :func:`actionable` and pass
    ``buttons=msg.buttons`` to ``gateway.send(...)``. Platforms without
    a button concept (WhatsApp, SMS, …) ignore the keyboard — the raw
    command text stays in the message body, tappable as plain text.

    ``session`` / ``session_edit`` declare the reply as one render of
    a LIVE session (see :mod:`.live_session`): the presentation
    layer keeps the session's one live message per chat and renders
    state changes by EDITING it instead of posting follow-ups.
    ``session`` names the session (``"riddle"``); ``session_edit``
    marks a continuation render — one that belongs in the existing
    live message even when the turn was typed rather than tapped.

    ``mentions`` is the reply's ping list: platform ids to notify
    (WhatsApp JIDs — the text must carry the matching
    ``@<local>`` form, the way /tagall does). The gateway
    forwards them only to adapters whose ``send`` declares
    them; every other adapter never sees the kwarg. A reply
    that names a member without this list is a plain message
    they never notice — the claim replies ride it (owner order
    2026-11-29).
    """

    __slots__ = ("text", "buttons", "session", "session_edit",
                 "media", "mentions")

    def __init__(self, text: str, buttons: Keyboard,
                 session: str = "", session_edit: bool = False,
                 media: dict | None = None,
                 mentions: list[str] | None = None) -> None:
        self.text = text
        self.buttons = buttons
        self.session = str(session or "")
        self.session_edit = bool(session_edit)
        # An optional media head: {"path": ..., "kind": "image"}
        # — the presentation layer sends the session's live
        # message as a media message (photo + caption + the
        # same keyboard) where the surface supports it; later
        # renders edit the caption in place.  None = text-only.
        self.media = media
        # The ping list (see the class docstring): ids to
        # notify, or None when the reply tags nobody.
        self.mentions = [str(m) for m in (mentions or [])] \
            if mentions else None

    def __contains__(self, needle: object) -> bool:
        # A reply IS its text for membership checks: handlers return
        # str on some paths and ActionableMessage on others (the
        # mute-ask settle returns the actionable form), so
        # ``"muted" in reply`` must answer from the text either way
        # instead of raising TypeError on the button-carrying form.
        return needle in self.text

    def __str__(self) -> str:
        return self.text

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"ActionableMessage(text={self.text[:40]!r}, buttons={self.buttons!r})"


def actionable(text: str, buttons: list, *, session: str = "",
               session_edit: bool = False,
               media: dict | None = None,
               mentions: list[str] | None = None) -> ActionableMessage:
    """Build a message with tappable inline buttons.

    ``buttons`` is ``[(label, command), …]`` — ``command`` is the chat
    command run on tap, with or without the leading slash
    (``"/proxy refresh"`` or ``"proxy refresh"``; the adapter normalizes
    it). A flat list lands on a single row; a list of ROWS (each a
    list of pairs) keeps its layout — handlers author whichever
    matches their display.

    ``session`` / ``session_edit`` declare a live-session render
    (see :class:`ActionableMessage`): an interactive flow's states
    render into ONE message, edited in place, never a chain of
    follow-up posts.

    ``mentions`` is the reply's ping list (see
    :class:`ActionableMessage`): platform ids to notify.

    Raises :class:`ValueError` if any callback payload exceeds Telegram's
    47-byte budget (after the adapter's HMAC signature is added).
    """
    def _pair(item) -> Button:  # type: ignore[no-untyped-def]
        # Rich actions (social.chat.action_schema.Action) lower to
        # their legacy pair here — duck-typed so this module keeps
        # no import of the schema that builds on it.
        if hasattr(item, "to_legacy"):
            item = item.to_legacy()
        label, command = item
        data = (command or "").strip()
        if data.startswith("/"):
            data = data[1:]
        # A URL payload is not callback data: it renders as a
        # URL button (Telegram's native link button) and is not
        # subject to the 47-byte callback budget.  Adapters
        # without URL buttons ignore it like any keyboard.
        if not data.startswith(("http://", "https://")):
            check_callback_data(data)
        return (str(label), data)

    items = list(buttons or [])
    nested = bool(items) and isinstance(items[0], (list, tuple)) \
        and bool(items[0]) \
        and (isinstance(items[0][0], (list, tuple))
             or hasattr(items[0][0], "to_legacy"))
    rows = items if nested else ([items] if items else [])
    keyboard: Keyboard = [[_pair(pair) for pair in row]
                          for row in rows if row]
    return ActionableMessage(text, keyboard, session=session,
                             session_edit=session_edit,
                             media=media, mentions=mentions)


def grid_layout(keyboard: Keyboard | None) -> Keyboard | None:
    """Reflow a keyboard to the GRID: two buttons per row.

    THE house standard for buttons, stated once, here (owner
    grid order, 2026-11-07 — it SUPERSEDES the 2026-11-05
    one-per-row "wide layout" law, which this function used to
    enforce by un-packing authored pairs back into single-button
    rows): action buttons pack two per row, in authored order,
    the same packing the menu grid uses
    (:func:`...control._pack_menu_rows`). A lone trailing button
    takes its own row. Named exceptions stay authored, not
    reflowed: confirm/cancel pairs (the :func:`buttons_for_text`
    confirm flow), ballots and the pick-list number keypad —
    tight grids where the pairing IS the meaning.
    """
    if not keyboard:
        return None
    flat = [btn for row in keyboard for btn in (row or ())]
    if not flat:
        return None
    return [flat[i:i + 2] for i in range(0, len(flat), 2)]


def wide_layout(keyboard: Keyboard | None) -> Keyboard | None:
    """Back-compat alias for :func:`grid_layout`.

    The name is a fossil of the retired 2026-11-05 one-per-row
    law; the function it names has packed the 2026-11-07 grid
    since the buttons completion. New code calls grid_layout.
    """
    return grid_layout(keyboard)


def _levelup_unspent(text: str) -> int:
    """Unspent attribute points named by a level-up points line in
    *text* — 0 when the text carries no such line, or none are left.

    Keys on the points line's own markers — ``Unspent: N`` (manual
    mode), ``(N unspent)`` (prompt mode, or an auto-spend remainder),
    ``already banked — N unspent`` — never on a bare "unspent"
    elsewhere, so a profile sheet's "Unspent points" row cannot
    fake it. The counts ride plain digits in the points line
    (``engine._points_line`` formats them raw), never styled.
    """
    import re as _re

    t = text or ""
    if ("attribute points!" not in t
            and "level-up points already banked" not in t):
        return 0
    m = _re.search(r"Unspent: (\d+)", t)
    if m:
        return int(m.group(1))
    m = _re.search(r"\((\d+) unspent", t)
    if m:
        return int(m.group(1))
    m = _re.search(r"already banked — (\d+) unspent", t)
    return int(m.group(1)) if m else 0


def _levelup_spend_rows() -> list:
    """The level-up fanfare's spend strip: one-tap +attr buttons
    per attribute, then the mode switch + the stats sheet.

    The spend pairs are the ``_stats_rows`` pairs verbatim
    (``agents.partner.runtime_games._stats_rows``) — same labels,
    same ``stats <attr> 1`` callbacks — so a fanfare tap reaches
    the exact ``/stats`` spend handler the sheet's buttons reach,
    and the Auto tap flips future points to auto-spend through
    the same ``/stats mode`` handler. A drift between the two
    strips is caught by the arena level-up tests.
    """
    from ...games.stats import STAT_NAMES

    pairs = [(f"+{a}", f"stats {a} 1") for a in STAT_NAMES]
    rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
    rows.append([("🤖 Auto-spend", "stats mode auto"),
                 ("📊 My stats", "stats")])
    return rows


def _buttons_for_text_inner(text: str) -> Keyboard | None:
    """Return contextual inline-keyboard buttons for an outgoing reply.

    Returns None when no pattern matches — the message goes out plain.
    Patterns are ordered most-specific first.
    """
    t = text or ""

    # ── Devon Hub screens — per-screen, dynamic keyboards ──
    # Matched on the screen's OPENING header (startswith): the hub
    # card MENTIONS every tool, so `in` matching would hand it a tool
    # screen's keyboard. Help is checked before the hub card (both
    # open with the hub header). Tool vs result is told apart by the
    # body's own markers: a result reports counts/failures, a tool
    # screen invites the action ("Tap Refresh", "Paste a BIN").
    from .hub import (BIN_HEADER, HUB_HEADER, PROXY_HEADER,
                      keyboard_for_screen)
    if t.startswith(HUB_HEADER + " — help"):
        return keyboard_for_screen("help")
    if t.startswith(HUB_HEADER):
        return keyboard_for_screen("hub")
    if t.startswith(PROXY_HEADER):
        if "⏳ cooling down" in t:
            return keyboard_for_screen("proxy_cooldown")
        if ("working proxies" in t or "no working proxies" in t
                or "refresh failed" in t):
            return keyboard_for_screen("proxy_result")
        return keyboard_for_screen("proxy")
    if t.startswith(BIN_HEADER):
        if "Paste a BIN" in t:
            return keyboard_for_screen("bin")
        return keyboard_for_screen("bin_result")

    # ── confirm-flow prompt (CONFIRMABLE commands: quit/forget) ──
    # handle_control's confirm gate writes "⚠️ confirm: /<kind> …"; the
    # buttons deliver "/<kind> confirm" / "/<kind> cancel", which the
    # gate resolves against the pending confirmation for this chat.
    if "⚠️ confirm:" in t:
        import re as _re
        # Delivered prompts carry the command styled
        # (``<code>/quit</code>``) — tolerate the markup (wave 70).
        m = _re.search(
            r"⚠️ confirm: (?:<[^>]+>)?/([a-z0-9_]+)(?:</[^>]+>)?", t)
        if m:
            kind = m.group(1)
            return [[("❌ Cancel", f"{kind} cancel"),
                     ("✅ Confirm", f"{kind} confirm")]]

    # ── game menu (/game, /game list, /game help) ──
    if "modes & mastery" in t and "/game <name>" in t:
        return [
            [("🎮 Join Game", "game join"), ("📊 Stats", "game stats")],
            [("🏆 Leaderboard", "game leaderboard")],
        ]

    # ── multiplayer game start blurb (mafia/connect4/…) ──
    if "is live — /game join to sit at the table" in t:
        return [[("🎮 Join", "game join")]]

    # ── live game indicator ──
    if "live game:" in t:
        return [[("🚪 Leave", "game quit"), ("📊 Stats", "game stats")]]

    # ── game results ──
    # The game-over card's head is a results shape too (markup
    # integrity, 2026-11-06): the card no longer prints
    # "/game rematch" as text, so a settle whose only results
    # text is the card must still earn the Rematch action here.
    # The rematch names the game that settled — parsed from the
    # card head, verbatim as the card spells it ("Rematch
    # trivia", never a hardcoded Arena or Expert): Next / Arena
    # / Expert were filler on a moment whose next steps are
    # Rematch and the leaderboard, plus the fairness proof for
    # games that play provably fair. A settle with no card head
    # ("The House wins" alone) earns a plain Rematch.
    # The head's game name rides Unicode bold now (2026-12-03:
    # ``**`` markers leaked as raw text because the final is
    # sent without Markdown parsing) — the derivation reads it
    # back with :func:`design.plain` and still matches the old
    # ``**`` form, so older messages keep deriving. A quoted
    # game name (``"arena"``) is stripped to the bare name:
    # a quoted name can never again kill the strip.
    # Every final also carries Profile (the player's own record)
    # and, when the settle unlocked a title, View + Equip for
    # that title — the equip button runs the real title command,
    # so it lands in the player's title state.
    if ("The House wins" in t or "points and coins credited" in t
            or "points credited · wagers settled in the purse" in t
            or ("🏁 " in t and " — final" in t)):
        import re as _re

        from ...games.fairness import FAIR_GAMES
        from ...games.skills import COMBAT_GAMES
        from ...social.chat.design import plain as _plain
        game = ""
        m = _re.search(r"🏁 (.+?) — final", t)
        if m:
            raw = m.group(1).strip().strip("*").strip()
            raw = raw.strip("\"“”'").strip()
            game = _plain(raw)
        label = f"🔁 Rematch {game}" if game else "🔁 Rematch"
        rows = [[(label, "game rematch"),
                 ("🏆 Leaderboard", "game leaderboard")]]
        # the Equip shortcut is the LAST title the settle unlocked —
        # one fight can unlock several (first win + the weave), and
        # the last line is the fight's headline title; View covers
        # the rest. search() would take the first (Gladiator).
        # The title in the line rides bold now — plain() it back
        # before the catalog lookup, or no title ever matches.
        m_titles = _re.findall(r"unlocked the title “([^”]+)”", t)
        m_title = m_titles[-1] if m_titles else None
        if m_title:
            from ...games.titles import TITLE_CATALOG
            tname = _plain(m_title.strip())
            match = next((x for x in TITLE_CATALOG if x.name == tname),
                         None)
            if match is not None:
                rows.append([("👑 View titles", "title"),
                             (f"⚔️ Equip {tname}", f"title set {match.id}")])
            else:
                rows.append([("👑 View titles", "title")])
        rows.append([("👤 Profile", "game profile"),
                     ("📊 Analysis", "game analysis from:final")])
        if game.lower() in FAIR_GAMES:
            rows.append([("🔒 Fairness", "game fair")])
        # A loss in a combat game leans to getting stronger, not
        # titles: the next steps are the skill catalogue and the
        # shop — both real commands — instead of an Equip row (no
        # title was unlocked). Duel/raid losses can't be told from
        # wins in pure text (the winner is a human name, not "The
        # House"), so only the house-win line earns the row.
        if "The House wins" in t and game.lower() in COMBAT_GAMES:
            rows.append([("📚 Browse skills", "skill school"),
                         ("🛒 Shop gear", "game shop")])
        # A level-up with points still unspent earns its spend strip
        # on top of the result strip: the fanfare names the points
        # but the player had to type ``/stats <attr>`` — the one-tap
        # +attr buttons (the same callbacks the /stats sheet sends)
        # plus the auto-spend switch make the fanfare actionable
        # where the points are named.
        if _levelup_unspent(t) > 0:
            rows = _levelup_spend_rows() + rows
        return rows

    # ── level-up points outside a game result ──
    # A points line can also ride a non-result message (a replay
    # recovery re-granting points) — the same spend strip, so the
    # points are spendable wherever they are named. The game-results
    # branch above returns first, so a finish never earns the strip
    # twice.
    if _levelup_unspent(t) > 0:
        return _levelup_spend_rows()

    # ── gift flow ──
    if t.startswith("🎁 gifting") or "\n🎁 gifting" in t:
        return [[("📜 History", "gift history")]]

    # ── generic help ──
    # The public-bot gate refusal ("try /game list to see what's
    # on") and the group-gate refusal ("/game list shows what's
    # on") both name the games list — the buttons run it, plus
    # Help for the catalog.
    if ("try /game list to see what's on" in t
            or "/game list shows what's on" in t):
        return [[("🎮 Games", "game list"), ("❓ Help", "help")]]

    # ── stack refusal — one game command per message ──
    # The refusal's own pointer is the games list.
    if "stacks can't include games" in t:
        return [[("🎮 Games", "game list")]]

    # ── proxy pool empty — one tap to rescrape ──
    if "pool empty — /proxy refresh to scrape+test" in t:
        return [[("🔄 Refresh pool", "proxy refresh")]]

    # ── proxy health empty — one tap to rebuild ──
    if "Tap `/proxy refresh`" in t:
        return [[("🔄 Refresh pool", "proxy refresh")]]

    # ── research proposals — approve / deny the latest ──
    if "approve: /research approve" in t and "deny: /research deny" in t:
        return [[("✅ Approve latest", "research approve latest"),
                 ("❌ Deny latest", "research deny latest")]]

    # ── build failure — jump to checkpoints to rewind/retry ──
    if "coding bot gave up after" in t or "the builder gave up after" in t:
        return [[("📋 Checkpoints", "checkpoints")]]

    # ── /play pick-list — tappable track numbers ──
    # Checked BEFORE the music-track pattern: pick-lists also start with
    # "🎵 "...".  The message ends with a "pick:<token>" marker; each
    # button fires "/play pick <token> <n>" which downloads+sends that
    # track.  Buttons are numbered to match the message lines.
    if "— pick one" in t and "pick:" in t:
        import re as _re
        m = _re.search(r"pick:([0-9a-f]{8})", t)
        if m:
            token = m.group(1)
            nums = _re.findall(r"^(\d{1,2})\.\s", t, _re.M)
            nums = nums[:8]
            if nums:
                row = [(n, f"play pick {token} {n}") for n in nums]
                # two rows of four keeps the keyboard compact
                return [row[:4], row[4:]] if len(row) > 4 else [row]

    # ── music track info — transport controls ──
    # (matches the "🎵 "Title"" track header, not error lines)
    if t.startswith("🎵 \u201c") and "couldn't make" not in t:
        return [[("⏸️ Pause", "play pause"), ("⏭️ Next", "play next")]]

    # ── tour results — one tap to re-run ──
    if "🧪 tour —" in t and "commands probed" in t:
        return [[("🔁 Re-run tour", "tour")]]

    # ── novel candidates — one pick button per copyable pick line ──
    # The add/search reply lists "`/novel add <query> pick <n>`" per
    # candidate; each button runs that pick (query prefix-truncated
    # to the 47-byte budget, the typed command stays exact).
    if "/novel add " in t and " pick " in t:
        import re as _re
        rows: list[list[tuple[str, str]]] = []
        for query, num in _re.findall(
                r"`/novel add (.+?) pick (\d+)`", t):
            suffix = f" pick {num}"
            budget = CALLBACK_PAYLOAD_LIMIT - len(
                f"novel add {suffix}".encode())
            ref = query[:max(0, budget)].rstrip()
            if not ref:
                continue
            btn = _personal_btn(f"📖 Pick {num}",
                                f"novel add {ref}{suffix}")
            if btn is not None:
                rows.append([btn])
        if rows:
            rows.append([("🏠 Home", "menu")])
            return rows

    # ── novel status screen — the screen's own next actions ──
    # Identified by its copyable status/directions command pair on
    # one slug; buttons mirror the designed screen (read/write
    # modes, directions, releases, home).
    if "`/novel status " in t and "`/novel directions " in t:
        import re as _re
        m = _re.search(r"`/novel status ([a-z0-9][a-z0-9\-]*)`", t)
        if m:
            slug = m.group(1)
            rows = [
                _personal_row(("📖 Read next", f"novel next {slug}"),
                              ("✍️ Write next",
                               f"novel continue {slug}")),
                _personal_row(("✍️ Chapter",
                               f"novel continue {slug} 1"),
                              ("📚 Whole arc",
                               f"novel arc {slug} write"),
                              ("🏁 Complete novel",
                               f"novel complete {slug}"),
                              ("♾️ Unending",
                               f"novel continue {slug} unending")),
                _personal_row(("🧭 Directions",
                               f"novel directions {slug}"),
                              ("🔍 Analyze",
                               f"novel analyze {slug}"),
                              ("🔔 Check releases",
                               f"novel releases {slug}")),
                [("🏠 Home", "menu")],
            ]
            rows = [r for r in rows if r]
            if len(rows) > 1:
                return rows

    # ── novel directions — one button per copyable direction line ──
    if "`/novel direction " in t:
        import re as _re
        rows = []
        for slug, did in _re.findall(
                r"`/novel direction ([a-z0-9][a-z0-9\-]*) "
                r"([a-z0-9][a-z0-9\-]*)`", t):
            btn = _personal_btn(f"🧭 {did}",
                                f"novel direction {slug} {did}")
            if btn is not None:
                rows.append([btn])
        if rows:
            rows.append([("🏠 Home", "menu")])
            return rows

    # ── novel follow / read — Read / Continue on the named slug ──
    # The follow reply names "/novel read <slug>" (and, when the
    # whole story is in, "/novel continue <slug>"); the buttons run
    # exactly those commands. A slug too long for the callback
    # budget loses its button, never a truncated one.
    if "/novel read " in t or "/novel continue " in t:
        import re as _re
        pairs: list[tuple[str, str]] = []
        for label, verb in (("📖 Read", "read"),
                            ("▶ Continue", "continue")):
            m = _re.search(rf"/novel {verb} ([a-z0-9][a-z0-9\-]*)", t)
            if not m:
                continue
            data = f"novel {verb} {m.group(1)}"
            try:
                check_callback_data(data)
            except ValueError:
                continue
            pairs.append((label, data))
        if pairs:
            return [pairs]

    # ── party screens — now playing / queue / skip / request ──
    # The party card opens "🎉 **<title>** — <state>" and carries a
    # "🧱 Wall:" footer; the auto-advance line opens "🎵 Now
    # playing: **".  The buttons re-enter /party verbs, so WhatsApp
    # derives its keyboards from the same rows.  Radio rows only
    # when the text says the radio is on.
    if (t.startswith("🎉 **") and "🧱 Wall:" in t) \
            or t.startswith("🎵 Now playing: **") \
            or " is LIVE!" in t:
        rows: list[list[tuple[str, str]]] = [
            [("⏭️ Skip", "party skip"), ("📋 Queue", "party show"),
             ("🧠 Trivia", "party trivia")]]
        if "📻 Radio on" in t:
            rows.append([("🎲 Different", "party radio different"),
                         ("⏹️ Stop radio", "party radio stop")])
        else:
            rows.append([("📻 Radio", "party radio status")])
        try:
            for row in rows:
                for _label, data in row:
                    check_callback_data(data)
        except ValueError:
            return None
        return rows

    return None


def _usage_error_keyboard(text: str, *, public_only: bool
                          ) -> Keyboard | None:
    """Declared actions for a rendered usage error, or None when
    *text* is not one (wave 17). Checked before every text-pattern
    derivation: error prose must never become buttons, and a retry
    of the exact invocation that just failed arity (bare /search
    earning "Search again" → bare /search) is a dead loop, not an
    action. Actions come from the registry via
    ``control.usage_error_from_text`` — declared verbs/choices and
    /help only, scope-filtered for the audience."""
    try:
        from .control import usage_error_from_text

        error = usage_error_from_text(text)
    except Exception:  # noqa: BLE001 - derivation never breaks a send
        return None
    if error is None:
        return None
    rows = error.buttons(public_only=public_only)
    if not public_only and rows and not any(
            data == HOME_BUTTON[1]
            for _label, data in (btn for row in rows for btn in row)):
        rows = rows + [[HOME_BUTTON]]
    return rows or None



# ── mined command mentions (wave 64) ────────────────────────────────────
# Owner correction: a reply that says "run /daily" with no button
# is a decorative command, not a fix. The curated patterns above
# cover known screens; this generic fallback covers the long tail:
# every concrete command a reply names (backticked, or after a
# run/type/send/try verb) earns a real button that runs it, on
# every surface whose derivation reaches here (Telegram bot,
# WhatsApp, Discord). Placeholder usages (``/cmd <arg>``) never
# mine — a button that can only earn a usage error is filler.
# Secret-bearing kinds never mine (their argument is a credential
# the owner types, never a callback payload).

_MINING_EXCLUDED = frozenset({
    "power", "keys", "provision", "connect", "login", "pair",
    "secret", "token", "password",
})


def mined_command_buttons(text: str, *,
                          public_only: bool = False) -> Keyboard | None:
    """Buttons for concrete ``/command`` mentions in *text*."""
    import re as _re

    t = text or ""
    if "/" not in t:
        return None
    try:
        from .control import CONTROL_COMMANDS, PUBLIC_COMMANDS, \
            parse_control
    except Exception:  # noqa: BLE001 - derivation never breaks a send
        return None
    candidates: list[str] = []
    # Backticked whole commands: `/storage disk cleanup`
    for m in _re.finditer(r"`(/[^`\n]{2,60})`", t):
        candidates.append(m.group(1).strip())
    # Verb phrases: run /daily, send /menu … Bare kind only —
    # the words after it in prose are prose ("run /daily first"
    # must not mine "daily first"); delimited forms above carry
    # their arguments explicitly.
    for m in _re.finditer(
            r"\b(?:run|type|send|try|tap|use)\s+"
            r"(/[a-z][a-z0-9_]*)\b",
            t, _re.I):
        candidates.append(m.group(1).strip())
    # Whole-line commands (the old copyable-command sections):
    # a line that IS a command, optionally framed.
    for m in _re.finditer(
            r"(?m)^\s*[│|]?\s*(/[a-z][a-z0-9_]*"
            r"(?:\s+[a-z0-9][a-z0-9_.\-]*){0,4})\s*$", t):
        candidates.append(m.group(1).strip())
    seen: set[str] = set()
    buttons: list[Button] = []
    for cand in candidates:
        cand = cand.rstrip(".,;:!?…)")
        if any(ch in cand for ch in "<>[]{}|…*"):
            continue
        words = cand[1:].split()
        if not words:
            continue
        kind = words[0].lower()
        if kind in _MINING_EXCLUDED or kind not in CONTROL_COMMANDS:
            continue
        if public_only and kind not in PUBLIC_COMMANDS:
            continue
        parsed = parse_control(cand)
        if parsed is None or parsed.kind == "error":
            continue
        data = cand[1:]
        if data in seen:
            continue
        seen.add(data)
        label = "▶ " + data[:28]
        btn = _personal_btn(label, data)
        if btn is not None:
            buttons.append(btn)
        if len(buttons) >= 6:
            break
    if not buttons:
        return None
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


def buttons_for_text(text: str) -> Keyboard | None:
    """The public face of :func:`_buttons_for_text_inner`: the same
    contextual keyboard, labels exactly as authored. Color rides
    the real platform style (Telegram Bot API 9.4 ``style``,
    derived from each callback's action verb in the adapter),
    never an emoji marker in the label (owner correction,
    2026-12-06).

    A usage error short-circuits to its declared actions
    (public-scope form) before any pattern runs."""
    usage_rows = _usage_error_keyboard(text, public_only=True)
    if usage_rows is not None:
        return usage_rows
    return (_buttons_for_text_inner(text)
            or mined_command_buttons(text, public_only=True))


# ── personal bot (USER-ONLY) — contextual keyboards ─────────────────────
# The personal bot is owner-only, so its replies carry richer keyboards
# than the gated bot's: category jumps for /help, power controls, and
# next-actions for search/task/mission/… The gated bot NEVER sees these —
# the adapter only calls :func:`personal_buttons_for` when
# ``self.owner_only`` is true (see ``TelegramBotAdapter.send``).
#
# Rules (same as the rest of the button system):
# * every callback is a real routable command — never a dead button;
# * a button whose payload would exceed the 47-byte budget is OMITTED,
#   never sent truncated (a truncated query would run the wrong query);
# * there is NO "Power On" button: the owner key must never travel
#   in a callback (visible in Telegram + logs), so a keyless tap
#   could only ever earn the usage text — an effect-free button,
#   i.e. filler (button audit F3, decided 2026-11-11). Power Off
#   and Power Status are real one-tap acts and stay; enabling is
#   typed (/power on <key>, or `nm power unlock`).
# * replies with no sensible next action get NO keyboard (None).


def _personal_btn(label: str, data: str) -> Button | None:
    """One personal button, or None when its payload exceeds budget.

    The label stays exactly as authored — color rides the real
    platform style (Telegram Bot API 9.4 ``style``, derived from
    the callback's action verb in the adapter), never an emoji
    marker (owner correction, 2026-12-06)."""
    try:
        check_callback_data(data)
    except ValueError:
        return None
    return (str(label), data)


def _personal_row(*pairs: tuple[str, str]) -> list[Button]:
    """One row of personal buttons, dropping over-budget entries."""
    row: list[Button] = []
    for label, data in pairs:
        btn = _personal_btn(label, data)
        if btn is not None:
            row.append(btn)
    return row


#: Per-kind button strips (dynamic buttons lane, 2026-12-06 — owner
#: order: every output carries its OWN buttons, derived from what the
#: message shows). Keyed by origin command kind; each strip is the
#: command's real next actions — sibling views and the acts that
#: follow from THIS output, never a generic strip. A kind whose strip
#: depends on the reply text or the origin's args (keys, voice, py,
#: emoji, music, vision, video watch/brief, searchhist, workflow,
#: macro, mock, glog, research) is handled by a bespoke branch in
#: :func:`personal_buttons_for` instead and is NOT in this table.
#: Kinds already served by a bespoke branch above (help, toolhub,
#: power, search, task, mission, status, providers, model,
#: impossible, book, wisdom read) are not repeated here.
PERSONAL_KIND_BUTTONS: dict[str, tuple[tuple[str, str], ...]] = {
    "anime": (("🎌 Genres", "genres"), ("📅 Schedule", "anischedule"),
              ("🏆 Top anime", "topanime")),
    "camwall": (("📋 Walls", "camwall list"),
                ("📊 Status", "camwall status"),
                ("🖥️ Served", "camwall served")),
    "checkmail": (("📬 Inbox", "checkmail"),),
    "checksms": (("📱 Inbox", "checksms"),),
    "data": (("📋 Datasets", "data list"), ("🧠 Mine", "data mine")),
    "env": (("📋 List", "env list"), ("📊 Status", "env status")),
    "evolve": (("📋 Proposals", "evolve list"),
               ("🔬 Audit", "evolve audit")),
    "fonts": (("📂 Categories", "fonts categories"),),
    "forget": (("🧠 Memories", "memories"),),
    "genres": (("📅 Schedule", "anischedule"),
               ("🏆 Top anime", "topanime")),
    "goals": (("📊 Briefing", "goals briefing"),
              ("🗓 Review", "goals review"),
              ("🎯 Focus", "goals focus")),
    "grill-me": (("📋 Plans", "grill-me plans"),
                 ("🤝 Commitments", "grill-me commitments"),
                 ("🏃 Runs", "grill-me runs")),
    "memories": (("🔍 Recall", "recall"),),
    "motivation": (("🔁 Another one", "motivation now"),
                   ("📖 Read more", "wisdom"),
                   ("🕰 History", "motivation history")),
    "macro": (("📋 List", "macro list"),),
    "mocap": (("📊 Status", "mocap status"),
              ("🎭 Rigs", "mocap rig list")),
    "novel": (("📚 Sources", "novel sources"),),
    "osint": (("🕸️ Clusters", "osint graph clusters"),
              ("📊 Stats", "osint graph stats")),
    "plan": (("📋 Plans", "plan list"), ("📊 Status", "plan status")),
    "proxy": (("📋 List", "proxy list"), ("🧪 Test", "proxy test"),
              ("🔄 Refresh pool", "proxy refresh")),
    "recall": (("🧠 Memories", "memories"),),
    "robot": (("🤖 Robots", "robot list"),
              ("📊 Status", "robot status")),
    "smarthome": (("🔍 Discover", "smarthome discover"),
                  ("📋 List", "smarthome list"),
                  ("📡 Subscriptions", "smarthome subscriptions")),
    "swarm": (("📋 Board", "swarm board"),),
    "tempmail": (("📬 Check mail", "checkmail"),
                 ("🗑 Forget", "tempmail forget")),
    "video": (("📺 Platforms", "video platforms"),
              ("🎬 My briefs", "video brief list")),
    "vnumber": (("📱 Check SMS", "checksms"),),
    "wisdom": (("📖 Traditions", "wisdom traditions"),
               ("🌱 Seeds", "wisdom seeds"),
               ("🕰 Timeline", "wisdom timeline")),
    "workflow": (("📋 List", "workflow list"),),
    "workspace": (("⬆️ Scale up", "workspace up"),
                  ("⬇️ Scale down", "workspace down")),
    # Wide rollout (feat/inline-buttons-wide): the long tail of
    # command kinds that had neither a table entry nor a bespoke
    # branch — every one of these strips is the kind's real next
    # actions, all routable commands.
    "schedule": (("🗓 Jobs", "schedule list"),
                 ("📊 Status", "schedule status")),
    "storage": (("🗄️ Dashboard", "storage"),
                ("🔍 Check full", "storage check full"),
                ("🧬 Migrations", "storage migrations"),
                ("💾 Backups", "storage backups"),
                ("🧹 Prune dry-run", "storage prune dry-run"),
                ("💽 Disk", "storage disk"),
                ("🧽 Disk cleanup", "storage disk cleanup")),
    "backup": (("📊 Status", "backup status"),
               ("📋 List", "backup list"),
               ("▶️ Run coordinator", "backup run"),
               ("💾 Run local", "backup run local"),
               ("✅ Verify", "backup verify")),
    "digest": (("🗞 News", "news"),
               ("📋 Briefing", "pulse")),
    "news": (("🗞 News", "news"),
             ("📋 Digest", "digest")),
    "arena": (("⚔️ Fight", "arena"),
              ("📊 Stats", "stats"),
              ("🏆 Leaderboard", "game leaderboard")),
    "health": (("❤️ Health", "health"),
               ("📊 Status", "status")),
    "finance": (("💰 Finance", "finance"),
                ("📊 Status", "status")),
}


def personal_buttons_for(text: str, last_command: str = "") -> Keyboard | None:
    """Inline keyboard for a personal-bot reply, or None.

    Keyed off the origin command (``last_command`` — the last inbound
    ``/command`` in this chat), not fragile text matching: the same reply
    text can follow different commands, and only the origin knows the
    next action. Returns None when the origin has no sensible buttons —
    the adapter then falls through to the shared ``buttons_for_text`` /
    footer patterns (game results, confirm prompts, …).
    """
    # Wave 17: a usage error gets its declared actions, never the
    # origin strip — bare /search must not earn "Search again"
    # (re-running the invocation that just failed) or "Save query"
    # for a query that was never given.
    usage_rows = _usage_error_keyboard(text, public_only=False)
    if usage_rows is not None:
        return usage_rows
    origin = (last_command or "").strip()
    kind = origin.lstrip("/").split(None, 1)[0].lower() if origin else ""
    # Callbacks are stored WITHOUT the leading slash (the adapter re-adds
    # it on tap); _last_command keeps the slash, so strip it once here.
    origin_cmd = origin.lstrip("/")
    rest = origin_cmd.split(None, 1)[1] if len(origin_cmd.split(None, 1)) > 1 else ""

    # ── stale-command notice — the retry is the notice's own words ──
    # The notice ("send it again and I'll pick it up") names the next
    # act; the tap re-sends the command that went stale. Keyed on the
    # notice text, never on the kind — any command can go stale.
    if "send it again and I'll pick it up" in (text or "") and origin_cmd:
        row = _personal_row(("↻ Send again", origin_cmd))
        if row:
            return [row]

    # ── /help /list — category jumps ──
    if kind in ("help", "list", "menu", "commands"):
        from .personal_commands import PERSONAL_HELP_CATEGORIES

        # Grid layout (owner order 2026-11-07, superseding the
        # 2026-11-05 one-per-row wide layout): categories pack
        # side by side, two per row — with eleven categories the
        # last one (All commands) closes the grid on its own row.
        singles: list[Button] = []
        for label, data in PERSONAL_HELP_CATEGORIES:
            btn = _personal_btn(label, data)
            if btn is not None:
                singles.append(btn)
        rows = [singles[i:i + 2]
                for i in range(0, len(singles), 2)]
        return rows or None

    # ── /toolhub — per-screen keyboards (origin + reply-text markers) ──
    # The origin tells the screen; the reply text refines it (the
    # cooldown notice is still a `toolhub proxy run` origin). Back walks
    # exactly one level up the stack: result → tool → hub. Every
    # payload is a real routable toolhub subcommand. Unknown subs get
    # None (the usage line they produce carries no keyboard).
    if kind == "toolhub":
        from .hub import keyboard_for_screen

        if not rest:
            return keyboard_for_screen("hub")
        if rest == "help":
            return keyboard_for_screen("help")
        if rest == "proxy":
            return keyboard_for_screen("proxy")
        if rest == "proxy run":
            if "⏳ cooling down" in (text or ""):
                return keyboard_for_screen("proxy_cooldown")
            return keyboard_for_screen("proxy_result")
        if rest == "bin":
            return keyboard_for_screen("bin")
        if rest.startswith("bin "):
            # The usage text (input too short — "Paste a BIN") is
            # still the bin TOOL screen, not a result: a result
            # keyboard here would point Back at the screen already
            # shown (R1 self-loop). Only a real result earns
            # bin_result — same marker as buttons_for_text below.
            if "Paste a BIN" in (text or ""):
                return keyboard_for_screen("bin")
            return keyboard_for_screen("bin_result")
        return None

    # ── /power — controls (no Power On button: see the rules above) ──
    if kind == "power":
        rows = [
            _personal_row(("🔌 Power Off", "power off"),
                          ("📊 Power Status", "power status")),
        ]
        return [r for r in rows if r] or None

    # ── /search /searchdeep — retry / deepen / save query / catalog ──
    if kind in ("search", "searchdeep"):
        rows: Keyboard = []
        retry = _personal_row(("🔁 Search again", origin_cmd))
        if kind == "search" and rest:
            deep = _personal_row(("🔬 Deep research", f"searchdeep {rest}"))
            if retry and deep:
                rows.append(retry + deep)
            elif retry:
                rows.append(retry)
            elif deep:
                rows.append(deep)
        elif retry:
            rows.append(retry)
        tail_pairs: list[tuple[str, str]] = []
        if rest:
            tail_pairs.append(("💾 Save query", f"remember {rest}"))
        tail_pairs.append(("📋 Commands", "list"))
        tail = _personal_row(*tail_pairs)
        if tail:
            rows.append(tail)
        return rows or None

    # ── task / mission — status + list ──
    if kind == "task":
        row = _personal_row(("📋 Task list", "task list"), ("📋 Commands", "list"))
        return [row] if row else None
    if kind == "mission":
        # An origin that names a mission ("mission status <id>")
        # earns THAT mission's own strip: Status / Results on the
        # id, plus the state-aware control (Resume for a paused or
        # stalled one, Retry for a failed one, Pause for a live
        # one) and Home. A bare /mission keeps the pinned
        # status/list strip (STATIC_KINDS).
        parts = rest.split()
        if len(parts) >= 2 and parts[0].lower() in (
                "status", "results", "pause", "resume", "cancel",
                "retry", "watch", "unwatch", "stall", "clear",
                "replan"):
            mid = parts[1].strip()
            if mid:
                body_lower = (text or "").lower()
                if "paused" in body_lower:
                    action = ("▶ Resume", f"mission resume {mid}")
                elif "failed" in body_lower:
                    action = ("🔁 Retry", f"mission retry {mid}")
                elif "stalled" in body_lower:
                    action = ("🧹 Clear stall", f"mission clear {mid}")
                else:
                    action = ("⏸ Pause", f"mission pause {mid}")
                rows = [
                    _personal_row(
                        ("📊 Status", f"mission status {mid}"),
                        ("📄 Results", f"mission results {mid}")),
                    _personal_row(action, HOME_BUTTON),
                ]
                rows = [r for r in rows if r]
                if rows:
                    return rows
        row = _personal_row(
            ("📊 Mission status", "mission status"),
            ("📋 Mission list", "mission list"),
        )
        return [row] if row else None

    # ── status / providers / model — cross-links ──
    if kind == "status" and rest.split(None, 1)[:1] == ["errors"]:
        # The failures detail view: page through the ledger with
        # the nav lines the view itself prints (the /wisdom read
        # shape — the buttons re-run exactly those commands), and
        # 📊 Status walks back to the card.
        import re as _re

        pairs: list[tuple[str, str]] = []
        prev = _re.search(r"← prev: (/status errors [^\n\r]+)",
                          text or "")
        nxt = _re.search(r"next → (/status errors [^\n\r]+)",
                         text or "")
        if prev:
            pairs.append(("⬅️ Previous", prev.group(1).strip()[1:]))
        if nxt:
            pairs.append(("Next ➡️", nxt.group(1).strip()[1:]))
        rows = []
        if pairs:
            row = _personal_row(*pairs)
            if row:
                rows.append(row)
        back = _personal_row(("📊 Status", "status"))
        if back:
            rows.append(back)
        return rows or None
    if kind == "status":
        # The failures drill-in: the ⚠️ All errors button opens the
        # full ledger (owner, 2026-12-06). It earns its place only
        # when the card actually shows the failures block — a
        # healthy card has nothing behind the button (dynamic
        # buttons: the strip reflects what the message shows).
        rows = []
        row = _personal_row(
            ("⚡ Power status", "power status"), ("📊 Providers", "providers")
        )
        if row:
            rows.append(row)
        if "partner failures (" in (text or ""):
            errors_row = _personal_row(("⚠️ All errors", "status errors"))
            if errors_row:
                rows.append(errors_row)
        return rows or None
    if kind == "providers":
        row = _personal_row(("📊 Status", "status"), ("📋 Commands", "list"))
        return [row] if row else None
    if kind == "model":
        row = _personal_row(("📊 Providers", "providers"), ("📋 Commands", "list"))
        return [row] if row else None

    # ── impossible — the reader's next acts, derived from the verb
    # and what the reply shows (digest → browse the shelf it just
    # filled; empty physics → run the digest; solve → status/attempt
    # on the claim it just created). Never a static strip.
    if kind == "impossible":
        verb = rest.split(None, 1)[0].lower() if rest else ""
        body = text or ""
        if verb == "digest":
            row = _personal_row(
                ("📚 Library", "impossible library"),
                ("🔭 Sources", "impossible sources"),
                ("📋 Queue", "impossible queue"),
            )
        elif verb == "physics":
            pairs = [("⚛ Digest now", "impossible digest"),
                     ("📚 Library", "impossible library physics")]
            if "Nothing shelved" in body or "unavailable" in body:
                pairs.insert(0, ("🔭 Physics sources",
                                 "impossible sources physics"))
            row = _personal_row(*pairs)
        elif verb in ("ask", "read", "library"):
            row = _personal_row(
                ("📚 Library", "impossible library"),
                ("⚛ Digest", "impossible digest"),
                ("🔭 Sources", "impossible sources"),
            )
        elif verb == "solve":
            import re as _re
            m = _re.search(r"Claim id: (\S+)", body)
            pairs = [("📋 Queue", "impossible queue")]
            if m:
                pairs = [("📊 Status", f"impossible status {m.group(1)}"),
                         ("🧪 Attempt", f"impossible attempt {m.group(1)}"),
                         ("🗺 Diagram", f"impossible diagram {m.group(1)}")]
            row = _personal_row(*pairs)
        elif verb == "sources":
            row = _personal_row(
                ("⚛ Digest", "impossible digest"),
                ("📚 Library", "impossible library"),
            )
        else:
            row = _personal_row(
                ("⚛ Digest", "impossible digest"),
                ("📚 Library", "impossible library"),
                ("📋 Queue", "impossible queue"),
                ("📖 Examples", "impossible examples"),
            )
        return [row] if row else None
    if kind == "book":
        row = _personal_row(
            ("📋 Book list", "book list"), ("📊 Book status", "book status")
        )
        return [row] if row else None

    # ── /wisdom read — book-style paging ──
    if kind == "wisdom" and rest.startswith("read"):
        # The read reply prints its own navigation lines:
        #   ← prev: /wisdom read <work> [chapter] <page>
        #   next → /wisdom read <work> [chapter] <page>
        # Buttons re-run exactly those commands (callback data is the
        # command without the slash — the adapter re-adds it on tap and
        # routes it through the normal command pipeline). Page 1 has no
        # prev line, so it gets no Previous button; the last page has
        # no next line, so it gets no Next button. An over-budget
        # command is dropped by _personal_row, never truncated — the
        # printed command in the message body stays as the fallback.
        import re as _re

        prev = _re.search(r"← prev: (/wisdom read [^\n\r]+)", text or "")
        nxt = _re.search(r"next → (/wisdom read [^\n\r]+)", text or "")
        pairs: list[tuple[str, str]] = []
        if prev:
            pairs.append(("⬅️ Previous", prev.group(1).strip()[1:]))
        if nxt:
            pairs.append(("Next ➡️", nxt.group(1).strip()[1:]))
        if pairs:
            row = _personal_row(*pairs)
            return [row] if row else None
        return None

    # ── dynamic buttons lane (2026-12-06): strips derived from the
    # reply text or the origin's args — the content's own next
    # actions. Each branch returns its keyboard or None (falling
    # through to the per-kind table below); None never suppresses
    # the table.
    body = text or ""

    # ── /keys — Set buttons for the services shown as "not set" ──
    # The missing keys ARE the content: one Set button per service
    # the board shows missing, mapped display name → service id.
    # A board with nothing missing earns nothing (the status
    # All-errors rule: a button earns its place only when the
    # message shows something behind it).
    if kind == "keys":
        import re as _re

        try:
            from ...accounts.provisioning import lookup_key_services
        except Exception:  # noqa: BLE001 - derivation never breaks a send
            lookup_key_services = None  # type: ignore[assignment]
        if lookup_key_services is not None:
            by_display = {s.display: s.id
                          for s in lookup_key_services()}
            missing: list[str] = []
            for m in _re.finditer(r"^  (.+?): not set", body, _re.M):
                sid = by_display.get(m.group(1).strip())
                if sid and sid not in missing:
                    missing.append(sid)
            if missing:
                pairs = [("🔑 Set " + sid, f"keys set {sid}")
                         for sid in missing]
                rows = [_personal_row(*pairs[i:i + 2])
                        for i in range(0, len(pairs), 2)]
                rows = [r for r in rows if r]
                if rows:
                    return rows
        return None

    # ── /models — Install buttons for items shown missing ──
    if kind == "models":
        import re as _re
        missing = []
        for m in _re.finditer(r"^• ([\w.-]+): missing", body, _re.M):
            if m.group(1) not in missing:
                missing.append(m.group(1))
        pairs = [("📦 Install " + n, f"models install {n}") for n in missing]
        pairs += [("🗺 Plan", "models plan"), ("✅ Verify", "models verify")]
        rows = [_personal_row(*pairs[i:i + 2]) for i in range(0, len(pairs), 2)]
        rows = [r for r in rows if r]
        return rows or None

    # ── /voice — Use buttons for the catalogue's listed voices ──
    # The catalogue exists to pick a voice: one Use button per
    # voice the list names (capped at four — the list is long and
    # the first voices are the pick). A `use` confirmation earns
    # the list back. A list that parses to no names earns nothing
    # rather than a self-looping List button.
    if kind == "voice":
        import re as _re

        if rest.startswith("use "):
            row = _personal_row(("🎙 List", "voice list"))
            return [row] if row else None
        names: list[str] = []
        for m in _re.finditer(r"^  [●○] (\S+) \[", body, _re.M):
            if m.group(1) not in names:
                names.append(m.group(1))
        if names:
            pairs = [("🎙 Use " + n, f"voice use {n}") for n in names[:4]]
            rows = [_personal_row(*pairs[i:i + 2])
                    for i in range(0, len(pairs), 2)]
            rows = [r for r in rows if r]
            if rows:
                return rows
        return None

    # ── /py — Re-run, but ONLY on an error ──
    # The error's fix path is running it again; a clean run is
    # finished and earns nothing. The origin carries the code, so
    # an over-budget re-run is dropped, never truncated.
    if kind == "py":
        if "Traceback" in body or "Error" in body:
            row = _personal_row(("🔁 Re-run", origin_cmd))
            if row:
                return [row]
        return None

    # ── /emoji — Make / Sticker on the searched words ──
    # Only plain-word queries: an emoji itself as the query names
    # it, and "make ❤️" would be nonsense.
    if kind == "emoji":
        import re as _re

        q = rest.strip()
        if q and len(q) <= 20 and _re.fullmatch(r"[A-Za-z ]+", q):
            row = _personal_row((f"🎨 Make {q}", f"emoji make {q}"),
                                (f"🖼 Sticker {q}", f"emoji sticker {q}"))
            if row:
                return [row]
        return None

    # ── /music — Full song on the composed topic + catalogue views ──
    if kind == "music":
        if rest and rest.split(None, 1)[0].lower() not in (
                "styles", "voices", "song", "bed", "full", "chain",
                "draft", "revise", "perform", "freestyle"):
            row = _personal_row(
                ("🎼 Full song", f"music full {rest}"),
                ("🎵 Styles", "music styles"))
            tail = _personal_row(("🎹 Voices", "music voices"))
            rows = [r for r in (row, tail) if r]
            return rows or None
        if rest.startswith("styles"):
            row = _personal_row(("🎹 Voices", "music voices"))
            return [row] if row else None
        if rest.startswith("voices"):
            row = _personal_row(("🎵 Styles", "music styles"))
            return [row] if row else None
        row = _personal_row(("🎵 Styles", "music styles"),
                            ("🎹 Voices", "music voices"))
        return [row] if row else None

    # ── /vision — sibling verbs on the same target ──
    # The same picture's other eyes, no retyping the path: describe
    # earns Read text + Document, read-text earns Document +
    # Describe, anything else on a target earns Describe + Read
    # text. No target (bare usage) earns nothing.
    if kind == "vision":
        parts = rest.split(None, 1)
        sub = parts[0].lower() if parts else ""
        target = parts[1].strip() if len(parts) > 1 else ""
        if target:
            if sub == "describe":
                verbs = (("📜 Read text", f"vision read-text {target}"),
                         ("📄 Document", f"vision document {target}"))
            elif sub == "read-text":
                verbs = (("📄 Document", f"vision document {target}"),
                         ("🖼 Describe", f"vision describe {target}"))
            else:
                verbs = (("🖼 Describe", f"vision describe {target}"),
                         ("📜 Read text", f"vision read-text {target}"))
            row = _personal_row(*verbs)
            if row:
                return [row]
        return None

    # ── /video watch / brief — the other verb on the same target ──
    if kind == "video":
        parts = rest.split(None, 1)
        sub = parts[0].lower() if parts else ""
        target = parts[1].strip() if len(parts) > 1 else ""
        if sub == "watch" and target:
            row = _personal_row(("📄 Brief", f"video brief {target}"))
            return [row] if row else None
        if sub == "brief" and target:
            row = _personal_row(("📺 Watch", f"video watch {target}"))
            return [row] if row else None
        # A search result / other verb falls through to the table
        # (platforms + saved briefs).

    # ── /searchhist — re-run the latest run ──
    # The list's first row IS its latest research run; its next
    # action is running it again (or deep). An empty history earns
    # nothing — there is nothing to re-run.
    if kind == "searchhist":
        import re as _re

        m = _re.search(r"^\s+\d{2}-\d{2} \d{2}:\d{2}\s+\S+\s+(.+)$",
                       body, _re.M)
        if m:
            q = m.group(1).strip()
            if q:
                row = _personal_row(("🔁 Re-run", f"search {q}"),
                                    ("🔬 Deep", f"searchdeep {q}"))
                if row:
                    return [row]
        return None

    # ── /research — re-run + save, like search ──
    if kind == "research":
        if rest:
            row = _personal_row(("🔁 Research again", origin_cmd),
                                ("💾 Save query", f"remember {rest}"))
            tail = _personal_row(("📋 Commands", "list"))
            rows = [r for r in (row, tail) if r]
            return rows or None
        return None

    # ── /workflow run / show — the script's next act, on its id ──
    if kind == "workflow":
        parts = rest.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "run":
            row = _personal_row(
                ("📊 Status", f"workflow status {parts[1].strip()}"))
            return [row] if row else None
        if len(parts) == 2 and parts[0].lower() == "show":
            row = _personal_row(
                ("▶ Run", f"workflow run {parts[1].strip()}"))
            return [row] if row else None
        # Other verbs fall through to the table (the list).

    # ── /macro <name> — run again + the index ──
    if kind == "macro" and rest \
            and rest.split(None, 1)[0].lower() != "list":
        row = _personal_row(("▶ Run again", origin_cmd),
                            ("📋 List", "macro list"))
        if row:
            return [row]
        # Bare / list falls through to the table.

    # ── /mock project list — Show per project the list names ──
    if kind == "mock":
        import re as _re

        if rest.startswith("project") and "mock projects:" in body:
            names = [m.group(1).strip() for m in _re.finditer(
                r"^· (\S+)\s*$", body, _re.M)][:4]
            if names:
                pairs = [("🖼 Show " + n, f"mock project show {n}")
                         for n in names]
                rows = [_personal_row(*pairs[i:i + 2])
                        for i in range(0, len(pairs), 2)]
                rows = [r for r in rows if r]
                if rows:
                    return rows
        return None

    # ── /glog — the deleted view walks back to the log ──
    if kind == "glog":
        if rest.startswith("deleted"):
            row = _personal_row(("📋 Log", "glog"))
        else:
            row = _personal_row(("🗑 Deleted", "glog deleted"))
        return [row] if row else None

    # ── /wisdom ask — the answer is the content ──
    # A new question needs new words, so an ask answer earns no
    # buttons (pinned by
    # test_wisdom_read_buttons.test_no_nav_lines_means_no_buttons:
    # a wrong-origin reply never inherits another view's strip).
    # Other wisdom views fall through to the table (the corpus's
    # browsable views).
    if kind == "wisdom" and rest.startswith("ask"):
        return None

    # ── /finance <verb> <symbol> — Quote / Signal on THAT symbol ──
    # The origin carries the symbol the reply is about ("finance
    # quote BTC"); the strip opens that symbol again instead of the
    # bare finance usage. A bare /finance falls through to the
    # table (the Finance / Status strip).
    if kind == "finance":
        import re as _re

        parts = rest.split()
        if len(parts) >= 2 and parts[0].lower() in (
                "quote", "analyze", "signal", "idea", "backtest",
                "compare", "watch"):
            symbol = parts[1].strip().upper()
            if symbol and _re.fullmatch(r"[A-Z0-9]{2,12}", symbol):
                rows = [
                    _personal_row(
                        (f"📈 Quote {symbol}", f"finance quote {symbol}"),
                        (f"📊 Signal {symbol}", f"finance signal {symbol}")),
                    _personal_row(("🔔 Alerts", "alert"), HOME_BUTTON),
                ]
                rows = [r for r in rows if r]
                if rows:
                    return rows
        # Bare /finance or a verb with no symbol: the table strip.

    # ── per-kind strips (the table above) ──
    strip = PERSONAL_KIND_BUTTONS.get(kind)
    if strip:
        rows = [_personal_row(*strip[i:i + 2])
                for i in range(0, len(strip), 2)]
        rows = [r for r in rows if r]
        if rows:
            return rows

    # Wave 64: no curated strip — mine the concrete commands the
    # reply itself names, so "run /x" text is never decorative.
    return mined_command_buttons(text)


# ── generic keyboard builders ─────────────────────────────────────────────
# Button rules (verified against Bot API 10.2 practice): labels are
# verb + object and unique within a keyboard; 1-2 buttons per row for
# sentence-length labels; destructive actions last and isolated;
# callback_data is namespaced screen:action:id with IDs, never labels —
# existing messages in users' chats must keep working after a redesign.


def nav_row(*items: tuple[str, str]) -> list[Button]:
    """One navigation row, identical on every screen (rule: nav last)."""
    row: list[Button] = []
    for label, data in items:
        check_callback_data(data)
        row.append((label, data))
    return row


# ── public bottom menu (BotFather list) ─────────────────────────────────

def public_menu_keyboard() -> list[list[str]]:
    """The PUBLIC command list as a bottom reply-keyboard grid.

    Retained as the BotFather-list mirror builder (its shape is
    pinned by tests), but the runtime no longer attaches it: the
    persistent catalog grid was retired by the 2026-11-06 menufix —
    the inline menu is the action surface, and clients still holding
    the grid get a one-time ReplyKeyboardRemove from the menu flow.

    Button text is the command itself (``"/help"``) — tapping one sends
    it as a message. 5 rows of named commands + one row per 4 public
    games (PUBLIC_GAME_COMMANDS, currently 48 games / 12 rows).
    Owner-only commands are never on the menu. Built from
    ``PUBLIC_COMMANDS`` so the menu can never drift from the grant
    table (the games come from PUBLIC_GAME_COMMANDS; the named rows
    are the fixed BotFather order).
    """
    from .control import PUBLIC_GAME_COMMANDS

    rows = [
        ["/help", "/search", "/news", "/book"],
        ["/music", "/play", "/video", "/podcast"],
        ["/tts", "/stt", "/look", "/image"],
        ["/lens", "/decode", "/dns", "/whois"],
        ["/cipher", "/wisdom", "/think", "/game"],
    ]
    games = [f"/{name}" for name in PUBLIC_GAME_COMMANDS]
    for i in range(0, len(games), 4):
        rows.append(games[i:i + 4])
    return rows

def _article(article_id: str, title: str, description: str,
             message_text: str) -> dict:
    """One InlineQueryResultArticle dict."""
    return {
        "type": "article",
        "id": article_id,
        "title": title,
        "description": description,
        "input_message_content": {"message_text": message_text},
    }


#: Games offered through inline mode. (label, /command)
_INLINE_GAMES: tuple[tuple[str, str], ...] = (
    ("🎮 Mafia", "/game mafia"),
    ("🎮 Wordchain", "/game wordchain"),
    ("🎮 Hangman", "/game hangman"),
    ("🎮 Trivia", "/game trivia"),
    ("🎮 Connect4", "/game connect4"),
    ("⚔️ PvP Duel", "/pvp"),
    ("🏟️ Arena", "/arena"),
)


def inline_results_for(query: str) -> list[dict]:
    """Build ``answerInlineQuery`` results for an inline query string.

    Tapping a result inserts its command text into the current chat, so
    the bot can be used in groups where it was never added.
    """
    q = (query or "").strip().lower()

    # "pack …" → experience-pack entries (Living Chat P4): the
    # inline-creation pack's surface. Tapping one posts
    # /pack open <id> into the current chat. Local import: the
    # pack registry imports the action schema, which imports
    # this module — a module-level import would cycle.
    if q == "pack" or q.startswith("pack "):
        from .packs import pack_inline_articles

        return pack_inline_articles(q[4:].strip())

    # Empty query → starter pack.
    if not q:
        return [
            _article("iq_game", "🎮 Start a game",
                     "Mafia, wordchain, hangman, trivia, connect4…",
                     "/game"),
            _article("iq_stats", "📊 My game stats",
                     "Posts /game stats so the bot answers with your profile",
                     "/game stats"),
            _article("iq_help", "❓ What can you do?",
                     "Game list and commands", "/game list"),
        ]

    # "game <name>" or a bare game name → matching game starters.
    results: list[dict] = []
    needle = q[5:].strip() if q.startswith("game ") else q
    for label, cmd in _INLINE_GAMES:
        if needle and needle in label.lower().replace("🎮 ", "").replace("⚔️ ", "").replace("🏟️ ", ""):
            game = cmd.split()[-1] if cmd.startswith("/") else cmd
            results.append(_article(
                f"iq_{game}", f"{label} — start it here",
                f"Posts {cmd} into this chat", cmd))
    if results:
        return results

    if q in ("stats", "stat", "profile"):
        return [_article("iq_stats", "📊 My game stats",
                         "Posts /game stats so the bot answers with your profile",
                         "/game stats")]
    if q in ("help", "commands", "games"):
        return [_article("iq_help", "❓ Game commands",
                         "Posts the game list into this chat", "/game list")]
    if q in ("pvp", "duel", "fight"):
        return [_article("iq_pvp", "⚔️ PvP Duel — challenge someone",
                         "Posts /pvp into this chat", "/pvp")]

    # Fallback: offer to drop the raw query as a game command.
    return [_article("iq_fallback", f"🎮 /game {q}",
                     "Try it as a game command", f"/game {q}")]


# ── text form of a keyboard (buttonless surfaces) ────────────────────────

#: Divider heading the text form of a keyboard on a surface that
#: cannot render buttons.
ACTION_LINES_DIVIDER = "── actions ──"


def buttons_to_action_lines(buttons: Any, platform: str | None = None,
                            parse_mode: str = "") -> str:
    """The text form of a keyboard: one tappable command line per
    button, ``label — /command`` — the WhatsApp bridge's text
    fallback shape, and the form the Telegram user account uses
    since 2026-12-10 (a user account cannot render inline or reply
    keyboards: Telegram accepts the markup and official clients
    silently show nothing, so the actions ride the message body
    instead — a leading ``/`` command IS tappable in clients).
    URL payloads ride as ``label — <url>`` lines: a URL is
    tappable as text too, and it is not a command. Dict items
    (the gateway's normalized rich-Action form, ``label``/``data``,
    or the Bot API form, ``text``/``callback_data``) read the same
    as ``(label, data)`` pairs. "" when nothing renders. Never
    raises."""
    try:
        lines: list[str] = []
        for row in buttons or []:
            for item in row or []:
                try:
                    if isinstance(item, dict):
                        label = str(item.get("label")
                                    or item.get("text") or "")
                        data = str(item.get("data")
                                   or item.get("callback_data") or "")
                    else:
                        label, data = item
                        label, data = str(label or ""), str(data or "")
                except (TypeError, ValueError):
                    continue
                if not data:
                    continue
                if data.startswith(("http://", "https://")):
                    lines.append(f"{label} — {data}" if label
                                 else data)
                else:
                    cmd = data if data.startswith("/") else f"/{data}"
                    from .output_style import copyable_command
                    shown = copyable_command(
                        cmd, platform or "telegram", parse_mode) \
                        if str(parse_mode or "").upper() == "HTML" \
                        else f"`{cmd}`"
                    lines.append(
                        f"{label} — {shown}" if label else shown)
        if not lines:
            return ""
        return "\n\n" + ACTION_LINES_DIVIDER + "\n" + "\n".join(lines)
    except Exception:  # noqa: BLE001 - a fallback never breaks a send
        return ""


def append_action_lines(text: str, buttons: Any,
                        platform: str | None = None,
                        parse_mode: str = "") -> str:
    """``text`` with the keyboard's text form appended — the whole
    degrade step for a buttonless surface. Idempotent: a text that
    already ends with this block passes through unchanged, so a
    send verb and its transport funnel cannot double the lines.
    "" when there is nothing to append."""
    block = buttons_to_action_lines(buttons, platform, parse_mode)
    if not block:
        return text
    body = str(text or "")
    if body.rstrip().endswith(block.strip()):
        return body
    if not body.strip():
        return block.lstrip("\n")
    return body.rstrip() + block


def append_reply_keyboard_lines(text: str, reply_keyboard: Any,
                                parse_mode: str = "") -> str:
    """A reply keyboard's text form for surfaces that render no
    keyboard (the Telegram user account): each cell is a move /
    command text a tap would have sent verbatim, so it rides as
    its own copyable action line — tap-to-copy, paste, send, the
    same typed path. Idempotent; "" keyboard (the hide verb)
    appends nothing. Never raises."""
    try:
        cells = [str(cell).strip()
                 for row in (reply_keyboard or [])
                 for cell in (row or []) if str(cell).strip()]
        if not cells:
            return text
        lines = []
        for cell in cells:
            if str(parse_mode or "").upper() == "HTML":
                from .output_style import copyable_command

                shown = copyable_command(cell, "telegram",
                                         parse_mode) \
                    if cell.startswith("/") else f"<code>{cell}</code>"
            else:
                shown = f"`{cell}`"
            lines.append(shown)
        block = "\n\n" + ACTION_LINES_DIVIDER + "\n" + "\n".join(lines)
        body = str(text or "")
        if body.rstrip().endswith(block.strip()):
            return body
        if not body.strip():
            return block.lstrip("\n")
        return body.rstrip() + block
    except Exception:  # noqa: BLE001 - a fallback never breaks a send
        return text
