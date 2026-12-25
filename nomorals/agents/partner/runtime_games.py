"""RuntimeGamesMixin: PartnerRuntime command group (games)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path
from typing import Any

from ...core.logging_setup import get_logger
from ...games.skills import COMBAT_GAMES
from ...llm.brain import brain_for
from ...social.chat.base import ChatKind, ChatRef
from ..notifier import Notifier
from .failures import record_failure
from .reply_claims import reply_content_key

_log = get_logger(__name__)


def _attached_photo(message: Any) -> tuple[str, str | None]:
    """The first photo/image attachment on an inbound ChatMessage.

    Returns (file_id, photo_hash). The hash is the bytes hash when
    the attachment is already on local disk (Telegram's getFile
    download, the WhatsApp bridge's local copy), else the file-id
    hash when only the platform handle survived. ("", None) when
    the message carries no photo. Fail-soft: a message the caller
    faked, or a file that vanished, never sinks the command — the
    caller falls back to the typed `photo:<id>` token.
    """
    media = getattr(message, "media", None) or []
    for ref in media:
        kind = str(getattr(ref, "kind", "") or "").lower()
        if kind not in ("photo", "image", "picture"):
            continue
        file_id = str(getattr(ref, "file_id", "") or "").strip()
        path = str(getattr(ref, "path", "") or "").strip()
        photo_hash: str | None = None
        if path:
            try:
                from pathlib import Path as _Path

                from ...games.tournaments_seasons import ScavengerHuntGame as _Hunt
                data = _Path(path).read_bytes()
                photo_hash = _Hunt.photo_hash_for_bytes(data)
            except Exception:  # noqa: BLE001 - fall back to file id
                photo_hash = None
        if photo_hash is None and file_id:
            try:
                from ...games.tournaments_seasons import ScavengerHuntGame as _Hunt
                photo_hash = _Hunt.photo_hash_for(file_id)
            except Exception:  # noqa: BLE001
                photo_hash = None
        return file_id, photo_hash
    return "", None


def _pop_opt(toks: list, *names: str) -> tuple:
    """Pop ``--name value`` / ``--name=value`` from a token list.

    Returns (value, remaining_tokens).  Last occurrence wins.
    """
    out: list = []
    val = None
    i = 0
    while i < len(toks):
        t = toks[i]
        hit = False
        for nm in names:
            if t == nm and i + 1 < len(toks):
                val = toks[i + 1]
                i += 2
                hit = True
                break
            if t.startswith(nm + "="):
                val = t.split("=", 1)[1]
                i += 1
                hit = True
                break
        if not hit:
            out.append(t)
            i += 1
    return val, out


def _fit_buttons(rows: list) -> list:
    """Drop (label, callback) pairs whose callback exceeds the
    47-byte budget, row by row. A dropped button is never sent
    truncated — a truncated query would run the wrong query.
    Rows left empty are dropped whole."""
    from ...social.chat.tgbot_buttons import check_callback_data

    out: list = []
    for row in rows or []:
        kept = []
        for label, data in row:
            try:
                check_callback_data(data)
            except ValueError:
                continue
            kept.append((label, data))
        if kept:
            out.append(kept)
    return out


def _game_start_rows(body: str) -> list:
    """Buttons for a game-start reply: Join when the start text
    invites it ("/game join" in the game's howto — mafia's
    table, the PvP lobby, the raid boss), Quit always. A solo
    start offers Quit only — there is no table to join."""
    rows: list = []
    if "/game join" in (body or ""):
        rows.append([("🎮 Join", "game join")])
    rows.append([("🚪 Quit", "game quit")])
    return rows


def _game_live_move_rows(engine: Any, chat_key: str,
                        player: Any = None, *,
                        exit_cmd: str = "game quit",
                        exit_label: str = "🚪 Quit") -> list | None:
    """Buttons for a live-table reply — the table card's own
    convention (``games.table.build_table_card``): the current
    options (at most 9 — tic-tac-toe needs all nine squares) as
    ``game move <rev> <opt>``, Pass when
    the game doesn't list one, and the exit action. Options are
    offered only to the player whose turn it is — anyone else
    gets the exit alone. A room that is waiting (not yet active)
    offers the exit alone; no room at all earns None (plain
    text, so the settle patterns can claim the reply).

    Module-level, not a mixin method, so the small stubs the
    game tests build (a SimpleNamespace with just
    ``_game_engine``) can drive the handlers that use it.
    """
    room = engine.live(chat_key)
    if room is None:
        return None
    exit_row = [(exit_label, exit_cmd)]
    if room.status != "active":
        return [exit_row]
    cur = getattr(room, "current", None)
    if cur is None or getattr(cur, "is_ai", False):
        return [exit_row]
    viewer = getattr(player, "key", None)
    if viewer is not None and cur.key != viewer:
        return [exit_row]
    game = engine.games.get(room.game)
    options: list[str] = []
    if game is not None:
        try:
            options = list(game.describe_options(room) or [])
        except Exception:  # noqa: BLE001 - the fence,
            options = []  # not the list, is the guard
    pairs = [(str(opt), f"game move {room.revision} {opt}")
             for opt in options[:9]]
    if not any(o.strip().lower() in ("pass", "/pass")
               for o in options):
        pairs.append(("Pass", f"game move {room.revision} /pass"))
    rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
    rows.append(exit_row)
    return rows


def _all_game_names(engine: Any) -> list[str]:
    """Every startable game name, in catalogue order (B3).

    The group tuples in catalogue order, filtered to what this
    engine actually registered — then any invented game (A1: they
    live in ``engine.games`` with no group tuple) appended, so the
    /game list buttons cover the whole catalogue, not just the 11
    easy games. Module-level so the list verb and the tests share
    the one enumeration.
    """
    from ...games.games.ambitious import AMBITIOUS_GAMES
    from ...games.games.arcade import ARCADE_GAMES
    from ...games.games.cards import CARDS_GAMES
    from ...games.games.casino import CASINO_GAMES
    from ...games.games.easy import EASY_GAMES
    from ...games.games.inbox import INBOX_GAMES
    from ...games.games.medium import MEDIUM_GAMES
    from ...games.games.puzzles import PUZZLE_GAMES
    from ...games.games.pvp import PVP_GAMES
    from ...games.games.wild import WILD_GAMES

    groups = (EASY_GAMES, MEDIUM_GAMES, AMBITIOUS_GAMES, WILD_GAMES,
              ARCADE_GAMES, CARDS_GAMES, CASINO_GAMES, PUZZLE_GAMES,
              PVP_GAMES, INBOX_GAMES)
    names = [g.name for group in groups for g in group
             if g.name in engine.games]
    names += [name for name in sorted(engine.games)
              if name not in names]
    return names


def _game_text_for_platform(text: str, chat_key: str) -> str:
    """Game state text for this chat's platform (A2).

    WhatsApp gets its markdown conversion (``**bold**`` → ``*bold*``,
    HTML tags stripped); every other platform is untouched. Never
    raises — a conversion failure returns the text as-is rather
    than eating the reply.
    """
    from ...games.whatsapp_format import format_game_text

    return format_game_text(text, chat_key)


def _leaderboard_text(engine: Any, game: str,
                      overrides: dict[str, str] | None,
                      chat_key: str) -> str:
    """The leaderboard for this chat's platform (A2).

    WhatsApp gets the dedicated WA renderer over the board's ranked
    entries (medals, ``*name* — score``); everywhere else the
    board's own render. Same entries, same order — only the
    rendering changes.
    """
    from ...games.whatsapp_format import (
        is_whatsapp,
        render_leaderboard_wa,
    )

    if is_whatsapp(chat_key):
        rows = engine.board.top(10, game=game,
                                name_overrides=overrides)
        title = "leaderboard" + (f" — {game}" if game else "")
        return render_leaderboard_wa(
            title, [(r.get("name", "?"), r.get("points", 0))
                    for r in rows])
    return engine.board.render(10, game=game, name_overrides=overrides)


def _balance_text(prof: Any, chat_key: str) -> str:
    """The wallet snapshot for this chat's platform (A2).

    WhatsApp gets the dedicated WA wallet renderer; everywhere
    else the plain coins/points line.
    """
    from ...games.whatsapp_format import is_whatsapp, render_coins_wa
    from ...social.chat.design import number as _design_number

    if is_whatsapp(chat_key):
        items = [f"{k}×{v}" for k, v in (prof.items or {}).items()]
        text = render_coins_wa(prof.name or prof.key, prof.coins, items)
        return text + f"\n✨ *{prof.points:,}* points"
    items = ", ".join(f"{k}×{v}" for k, v in (prof.items or {}).items()) or "none"
    return (f"🪙 {_design_number(f'{prof.coins:,}')} · "
            f"{_design_number(f'{prof.points:,}')} points · items: {items}")


def _live_combo_moves(engine: Any, chat_key: str,
                      learned: Any) -> list[str]:
    """Move texts (``combo <first> + <second>``) for the combos the
    player knows that the live game in this chat accepts as a move.
    Only a combo the player knows AND the live game accepts earns
    a move — a combo for a fight that isn't live, or a game that
    takes no combos, earns none.

    The one enumeration rule for known combos, shared by the inline
    cast buttons (:func:`_live_combo_pairs`) and the bottom action
    menu (:func:`_game_action_menu`) — one rule, two surfaces.
    """
    from ...games.skills import COMBO_CATALOG
    moves: list[str] = []
    room = engine.live(chat_key) if chat_key else None
    if room is None:
        return moves
    game = engine.games.get(room.game)
    if game is None:
        return moves
    for (first, second), _combo in sorted(
            COMBO_CATALOG.items(), key=lambda kv: kv[1].name):
        if first not in learned or second not in learned:
            continue
        move = f"combo {first} + {second}"
        try:
            accepts = bool(game.is_move_text(move))
        except Exception:  # noqa: BLE001 - a game that can't
            accepts = False  # answer takes none
        if accepts:
            moves.append(move)
    return moves


def _live_combo_pairs(engine: Any, chat_key: str,
                      learned: Any) -> list[tuple[str, str]]:
    """Cast buttons for combos the player knows that the live game
    in this chat accepts as a move. Only the combos the player
    knows AND the live game accepts as a move earn a button — a
    combo for a fight that isn't live, or a game that takes no
    combos, earns none. The revision fences the tap to this table.

    Module-level like ``_game_live_move_rows`` so the small stubs
    the game tests build can drive the handlers that use it.
    Shared by the skill list's "your combos" section and the
    ``/skill combos`` catalog — one rule, two surfaces.
    """
    from ...games.skills import find_combo
    pairs: list[tuple[str, str]] = []
    room = engine.live(chat_key) if chat_key else None
    if room is None:
        return pairs
    for move in _live_combo_moves(engine, chat_key, learned):
        first, _, second = move[len("combo "):].partition(" + ")
        combo = find_combo(first.strip(), second.strip())
        if combo is None:
            continue
        pairs.append((f"⚡ Cast {combo.name}",
                      f"game move {room.revision} {move}"))
    return pairs


#: Games whose fights take the combat vocabulary (attack / fury /
#: defend / focus / potion / skill <name> / combo <a> + <b>) — the
#: arena and its duel/raid siblings. Every other game keeps today's
#: behaviour: no action menu, typed moves or its own buttons only.
#: Lives in :mod:`nomorals.games.skills` now — one rule shared by
#: the move path and the settle derivation (see COMBAT_GAMES there).

#: The basic attacks every fighter has — no learning needed. A
#: basic earns a menu key only when the live game accepts it as a
#: move (``is_move_text``), so a combat game that drops one loses
#: it from the menu instead of offering a dead key.
_COMBAT_BASICS = ("attack", "fury", "defend", "focus", "potion")


def _game_action_menu(engine: Any, chat_key: str) -> list[list[str]] | None:
    """The bottom-keyboard action menu for a live combat game: the
    current player's OWN moves, as plain move texts — basics, the
    active skills they learned, and the combos both halves of which
    they know. A tap on one sends exactly that text, so it flows
    through the SAME typed-move path (``_route_game_move`` →
    ``engine.move``) as typing it — no parallel execution path.

    Returns None when there is no menu to show: no live room, a
    non-combat game, or no human to move (an AI seat's turn, or a
    room still waiting). The menu tracks the turn: in a duel it is
    the current seat's moves, refreshed on every move reply.
    Unlearnt skills never appear — neither as ``skill <name>`` nor
    inside a combo. Passive skills never appear either: they are
    always on, never cast.
    """
    room = engine.live(chat_key) if chat_key else None
    if room is None:
        return None
    if str(getattr(room, "game", "") or "") not in COMBAT_GAMES:
        return None
    game = engine.games.get(room.game)
    if game is None:
        return None
    cur = getattr(room, "current_human", None)
    if cur is None:
        return None
    key = str(getattr(cur, "key", "") or "")
    if not key:
        return None

    def _accepts(move: str) -> bool:
        try:
            return bool(game.is_move_text(move))
        except Exception:  # noqa: BLE001 - a game that can't
            return False  # answer takes none

    # Learned skills, from the live store (the fight's own snapshot
    # was mirrored from the same store when the room opened, so the
    # two agree for the whole fight — and a skill learned between
    # fights appears on the next game's menu). A stub engine with
    # no store falls back to the room's mirrored list.
    learned: list[str] = []
    try:
        db = getattr(engine, "db", None)
        if db is not None:
            from ...games.skills import SkillStore
            learned = list(SkillStore(db).learned(key))
    except Exception:  # noqa: BLE001 - the menu never breaks a turn
        learned = []
    if not learned:
        learned = [str(s) for s in
                   (room.state.get("skills", {}) or {}).get(key, [])]
    from ...games.skills import SKILL_CATALOG
    skill_moves: list[str] = []
    for slug in learned:
        defn = SKILL_CATALOG.get(slug)
        if defn is None or defn.kind != "active":
            continue
        move = f"skill {slug}"
        if _accepts(move):
            skill_moves.append(move)
    combo_moves = _live_combo_moves(engine, chat_key, learned)
    basics = [verb for verb in _COMBAT_BASICS if _accepts(verb)]

    rows: list[list[str]] = []
    # Basics, three to a row, with the pass command riding the
    # last cell — "/pass" is an engine command, not a move text,
    # so it skips the is_move_text filter: it is always valid in
    # a live room.
    basic_cells = [*basics, "/pass"]
    rows.extend(basic_cells[i:i + 3]
                for i in range(0, len(basic_cells), 3))
    rows.extend(skill_moves[i:i + 2]
                for i in range(0, len(skill_moves), 2))
    rows.extend([move] for move in combo_moves)
    return rows or None


def _actionable_or_text(text: str, rows: list, *, session: str = "",
                        session_edit: bool = False,
                        media: dict | None = None) -> Any:
    """``actionable(text, rows)`` with over-budget pairs dropped;
    plain ``text`` when none survive — the reply then falls
    through to the content patterns (a settle still earns its
    rematch) instead of shipping the wrong strip.

    ``session`` / ``session_edit`` declare the reply as one render
    of a live session (see :mod:`.tgbot_buttons`): the flow's
    states edit ONE message in place instead of spawning a
    follow-up per tap. Empty session = today's plain reply.
    ``media`` rides the ActionableMessage's media head (photo +
    caption + the same keyboard) — None = text-only, as today.
    """
    from ...social.chat.tgbot_buttons import actionable

    fitted = _fit_buttons(rows)
    if not fitted:
        return text
    return actionable(text, fitted, session=session,
                      session_edit=session_edit, media=media)


#: The stats flow's live-session name: the attribute sheet and the
#: profile it links to are two views of ONE live message, edited
#: in place per tap (owner live defect 2026-12-03 — three +mana
#: taps spawned three messages).
_STATS_SESSION = "stats"

#: The skills flow's live-session name: the learnt-only list, the
#: school catalogue, and the combos catalogue are views of ONE
#: live message — Browse / Back taps edit it in place.
_SKILLS_SESSION = "skills"

#: The mastery flow's live-session name: the board and a game's
#: detail are views of ONE live message.
_MASTERY_SESSION = "mastery"

#: The shop flow's live-session name: the shop shelf and the kit
#: are views of ONE live message — Shop / Inventory / Back taps
#: edit it in place.
_SHOP_SESSION = "shop"

#: Platforms whose inline-button taps edit the live message in
#: place. Telegram's three endpoints edit; WhatsApp keeps fresh
#: sends — the owner asked for Telegram only here, and WhatsApp's
#: edit window (15 minutes, bridge-held) is not a promise to lean
#: on. Anything unlisted (local, SMS, Discord, unknown) also
#: keeps today's fresh-send behaviour.
_TELEGRAM_EDIT_PLATFORMS = frozenset(
    {"telegram", "telegram-bot", "telegram-personal"})


def _edits_in_place(player: Any) -> bool:
    """True when this player's taps edit the live message in place
    — Telegram only (see ``_TELEGRAM_EDIT_PLATFORMS``). A player
    with no platform (unit stubs, console calls) gets False: the
    reply stays exactly today's fresh send."""
    platform = str(getattr(player, "platform", "") or "").strip().lower()
    return platform in _TELEGRAM_EDIT_PLATFORMS


def _stats_edits_in_place(player: Any) -> bool:
    """True when the stats flow may declare its live session for
    this player — Telegram only (see ``_TELEGRAM_EDIT_PLATFORMS``).
    A player with no platform (unit stubs, console calls) gets
    False: the reply stays exactly today's fresh send."""
    return _edits_in_place(player)


def _stats_rows(unspent: int) -> list:
    """The stats sheet's button rows for this unspent balance:
    one +attr button per attribute while points remain, then the
    Profile and Analysis buttons. Shared by the display, spend,
    and failed-spend renders so every state of the flow carries
    the same actions."""
    from ...games.stats import STAT_NAMES

    pairs: list[tuple[str, str]] = []
    if unspent > 0:
        pairs = [(f"+{a}", f"stats {a} 1") for a in STAT_NAMES]
    pairs.append(("👤 Profile", "game profile"))
    pairs.append(("📊 Analysis", "game analysis from:stats"))
    return [pairs[i:i + 2] for i in range(0, len(pairs), 2)]


def _analysis_chart_path(runtime: Any, player_key: str) -> str:
    """Where one player's analysis chart PNG lives.

    The data home's ``games/analysis_charts`` dir, one file per
    player per day — a re-render overwrites instead of
    accumulating. No home (tests, console) falls back to a temp
    dir: the file only has to live until the send in the same
    turn, and the chart render is best-effort anyway.
    """
    try:
        settings = getattr(getattr(runtime, "context", None),
                           "settings", None)
        home = getattr(settings, "home", None) if settings else None
    except Exception:  # noqa: BLE001 - no home, temp file
        home = None
    stamp = time.strftime("%Y%m%d")
    safe = "".join(c if c.isalnum() or c in "-_" else "_"
                   for c in str(player_key))
    if home:
        return str(Path(str(home)) / "games" / "analysis_charts"
                   / f"{safe}-{stamp}.png")
    import tempfile

    return str(Path(tempfile.gettempdir())
               / f"devon-analysis-{safe}-{stamp}.png")


def _charagent_graph(store: Any) -> Any:
    """Load the shared character RelationshipGraph (the
    ``_relationships.json`` sidecar next to the character files).

    Mirrors the tool path (tools/characters.py): load it, pass it to
    ``converse()``, save it after — converse's internal throwaway
    graph would silently discard the relationship growth."""
    import json

    from ...characters.relationships import RelationshipGraph

    g = RelationshipGraph()
    p = store.dir / "_relationships.json"
    if p.exists():
        try:
            g = RelationshipGraph.from_dict(json.loads(p.read_text("utf-8")))
        except Exception as e:
            record_failure("runtime_games._charagent_graph", e)
    return g


def _charagent_save_graph(store: Any, graph: Any) -> None:
    import json

    try:
        (store.dir / "_relationships.json").write_text(
            json.dumps(graph.to_dict(), indent=1), encoding="utf-8")
    except Exception as e:
        record_failure("runtime_games._charagent_save_graph", e)


def _character_voice_audio(char: Any, line: str) -> tuple[str, str, str]:
    """Render a character's line in their own voice.

    Audit gap R1-44: the generative specialists in
    ``characters/specialists.py`` were implemented but never invoked.
    This is the voice rung's call site — ``/charagent talk`` renders
    the character's line via ``character_voice`` (XTTS clone), then
    chains ``swap_voice`` (RVC) when the character names an RVC model,
    exactly the ladder's ``character_voice_rvc`` job: RVC converts a
    rendered line into the character's voice identity, and the code
    rung is the unswapped render delivered as-is.

    Returns (path, backend, reason): ``path`` is the wav to deliver
    ("" when nothing was rendered), ``backend`` names the TTS backend
    that rendered it, ``reason`` is "" on success and the specialist's
    honest wall otherwise. Never raises.
    """
    from ...characters.specialists import character_voice, swap_voice

    try:
        res = character_voice(char, line)
    except Exception as e:
        record_failure("runtime_games._character_voice_audio", e)
        return "", "", f"voice render failed: {e}"
    if not res.get("ok"):
        return "", "", str(res.get("reason") or "voice render failed")
    path = str(res.get("path") or "")
    backend = str(res.get("backend") or "")
    if not path:
        return "", backend, "voice render produced no audio"
    if getattr(char, "rvc_model", ""):
        try:
            swapped = swap_voice(char, path)
        except Exception as e:
            record_failure("runtime_games._character_voice_audio.swap", e)
            swapped = {"ok": False}
        if swapped.get("ok") and swapped.get("path"):
            return str(swapped["path"]), backend, ""
        # The RVC swap failed: the unswapped render is delivered
        # as-is (the ladder job's code rung), never a crash, never
        # silence.
        _log.debug("rvc swap failed for %s: %s",
                   getattr(char, "name", "?"),
                   swapped.get("reason") or "unknown")
    return path, backend, ""


def _character_face_image(char: Any, target_path: str, *,
                          vault_dir: Any = None, out_path: Any = None
                          ) -> tuple[str, str, str]:
    """Put the character's face onto ``target_path`` via ``swap_face``.

    The face rung's call site — ``/charagent swap`` renders the
    character onto a target image through the guarded swap (vault,
    identity lock, watermark, sidecar), exactly the ladder's
    ``character_face`` job: the swap is the model rung, and the code
    rung is the target image delivered as-is.

    Returns (path, sidecar, reason): ``path`` is the swapped render
    ("" when nothing was swapped), ``sidecar`` the guard's sidecar
    ("" on failure), ``reason`` is "" on success and the specialist's
    honest wall otherwise. Never raises.
    """
    from ...characters.specialists import swap_face

    try:
        res = swap_face(char, target_path, vault_dir=vault_dir,
                        out_path=out_path)
    except Exception as e:
        record_failure("runtime_games._character_face_image", e)
        return "", "", f"face swap failed: {e}"
    if not res.get("ok"):
        return "", "", str(res.get("reason") or "face swap failed")
    path = str(res.get("path") or "")
    if not path:
        return "", "", "face swap produced no image"
    return path, str(res.get("sidecar") or ""), ""


def _game_text_derives_buttons(text: str) -> bool:
    """True when the adapter would derive an inline strip from
    *text* (the game-results derivation in tgbot_buttons). The
    move and command keyboards ask this before hiding the menu:
    a reply that derives buttons must not carry the hide verb,
    or the strip dies with it."""
    try:
        from ...social.chat.tgbot_buttons import buttons_for_text
        return buttons_for_text(text or "") is not None
    except Exception:  # noqa: BLE001 - derivation never eats a reply
        return False


def _game_clear_text_cap(platform: str) -> int:
    """The text length under which a reply is short enough to carry
    the hide verb itself (a long reply takes the reader route,
    which cannot carry it — the carrier goes instead). The
    platform's own cap; 4096 when unknown. Never raises."""
    try:
        from ...social.chat.platform_limits import for_platform

        limits = for_platform(platform)
        if limits is not None and limits.max_text:
            return int(limits.max_text)
    except Exception:  # noqa: BLE001 - the cap never eats a reply
        pass
    return 4096


class RuntimeGamesMixin:
    """RuntimeGamesMixin for :class:`PartnerRuntime`."""

    @property
    def _delete_pending(self) -> dict[str, float]:
        """Pending /game delete confirmations: player_key -> expiry.

        Per runtime instance, lazily created. This was a class
        attribute shared by every runtime in the process — one
        test's pending confirmation leaked into the next test's
        "nothing to confirm" (and one runtime's into another's).
        In-memory is fine — if the bot restarts, the user just
        runs /game delete again. Mirrors the gift flow's
        5-minute window.
        """
        pending = self.__dict__.get("_delete_pending")
        if pending is None:
            pending = self.__dict__["_delete_pending"] = {}
        return pending

    def _group_system_blocked(self, chat_key: str) -> bool:
        """§33 for game surfaces: True when ``chat_key`` is a
        group the group surface KNOWS and the room is
        unclaimed — Devon's bot systems don't play there.
        Anything the surface doesn't know (DMs, duel relays,
        test rigs without a group store) is not a group-system
        surface and is never blocked here; a gate error also
        never blocks a game (the strict gates live in the
        group surface and the group runtime)."""
        try:
            surface = self._group_surface()
            if chat_key not in surface.store.data:
                return False
            if surface.system_output_allowed(chat_key):
                return False
            surface._audit(chat_key, "system_output_suppressed",
                           what="game")
            surface.store.save()
            return True
        except Exception:  # noqa: BLE001 - never break games
            return False

    # ── group games: daily quiz, tournaments, async games ───────────────
    # The /game quiz | tournament | mystery | hunt | election verbs.
    # Each is a thin command shell over the game organs
    # (daily_quiz, tournaments, tournaments_seasons) — the rules live
    # there, this layer only resolves the sender, loads the group's
    # state, and renders the reply with its own buttons + a Home row.

    def _group_games_home_rows(self) -> list:
        return [[("🏠 Home", "game list")]]

    def _quiz_group_admin_ok(self, message: Any) -> bool:
        """Group-admin proof for the quiz config gate (operator,
        or the platform's own word that this sender admins the
        group) — the existing ``_group_admin_ok`` check, guarded
        the same way the contacts export guards it: no adapter,
        no proof, no crash — False, never an exception. Telegram
        and WhatsApp both answer it through their adapter's
        ``admin_member`` (WhatsApp from the group roster,
        Telegram from getChatMember)."""
        fn = getattr(self, "_group_admin_ok", None)
        if not callable(fn):
            return False
        try:
            return bool(fn(message))
        except Exception:  # noqa: BLE001 - no proof, no admin
            return False

    def _group_games_name(self, player: Any) -> str:
        name = (getattr(player, "name", "") or "").strip()
        return name or getattr(player, "key", "")

    def _control_quiz(self, parts: list, chat_key: str, *,
                      player: Any = None, kind: str = "dm",
                      is_owner: bool = True,
                      is_group_admin: bool | None = None) -> Any:
        from ...core.ids import new_short_id
        from ...games.daily_quiz import (
            QUIZ_DEFAULT_HOUR_UTC,
            DailyQuizStore,
            QuizRound,
            answer_round,
            close_round,
            deal_quiz_question,
            quiz_answer_buttons,
            quiz_root,
            quiz_status,
            render_quiz_post,
        )

        # Config gate: in a group only a group admin (or the
        # owner) may change the quiz — on / off / hour / now /
        # close. Answering and reading the status stay open to
        # every member. ``is_group_admin`` arrives from the
        # message path (``_quiz_group_admin_ok``); None means the
        # caller could not prove it either way, which refuses
        # exactly like a proved non-admin — a clear refusal, never
        # a silent no-op. DMs and the console are not groups: the
        # owner is the only party there.
        def _config_denied() -> str | None:
            if str(kind).lower() != "group":
                return None
            if is_owner or is_group_admin is True:
                return None
            return ("⛔ only a group admin can change the daily quiz — "
                    "ask a group admin to run this. (If you are an "
                    "admin and this keeps failing, I couldn't reach "
                    "the platform to confirm it.)")

        store = DailyQuizStore(quiz_root(self.context))
        sub = parts[1].lower() if len(parts) > 1 else "status"
        if sub == "status":
            rows: list = []
            if _config_denied() is None:
                rows = [[("▶️ Quiz on", "game quiz on"),
                         ("⏹️ Quiz off", "game quiz off")],
                        [("❓ Quiz now", "game quiz now")]]
            return _actionable_or_text(
                quiz_status(store, chat_key),
                rows + self._group_games_home_rows())
        if sub == "on":
            if player is None:
                return "quiz needs a chat sender — run it where the group plays."
            denied = _config_denied()
            if denied is not None:
                return denied
            hour = QUIZ_DEFAULT_HOUR_UTC
            if len(parts) > 2:
                try:
                    hour = int(parts[2])
                except ValueError:
                    return "hour must be 0–23 (UTC) — e.g. /game quiz on 18."
                if not 0 <= hour <= 23:
                    return "hour must be 0–23 (UTC)."
            data = store.load(chat_key)
            data["enabled"] = True
            data["hour_utc"] = hour
            store.save(chat_key, data)
            return _actionable_or_text(
                f"🧠 daily quiz is on — a question lands here every day "
                f"at {hour:02d}:00 UTC.\n"
                f"`/game quiz now` posts one right away, "
                f"`/game quiz hour <0–23>` moves it.",
                [[("❓ Quiz now", "game quiz now"),
                  ("⏹️ Quiz off", "game quiz off")]]
                + self._group_games_home_rows())
        if sub == "off":
            denied = _config_denied()
            if denied is not None:
                return denied
            data = store.load(chat_key)
            data["enabled"] = False
            store.save(chat_key, data)
            note = "🧠 daily quiz is off in this group."
            res = close_round(store, chat_key, context=self.context)
            if res.get("closed"):
                note += (f"\n📯 the open round closed — the answer was "
                         f"{res['answer_letter']}. {res['answer']} "
                         f"({res['correct']}/{res['answered']} correct).")
            elif res.get("reason") not in ("no open round", "already closed"):
                # The round stays open (its points are not folded
                # yet) — say so, instead of reporting "off" as if
                # everything settled.
                note += (f"\n⚠️ the open round couldn't close "
                         f"({res['reason']}) — it stays open and "
                         f"will retry.")
            return _actionable_or_text(
                note,
                [[("▶️ Quiz on", "game quiz on")]]
                + self._group_games_home_rows())
        if sub == "hour":
            if len(parts) < 3:
                data = store.load(chat_key)
                return (f"quiz hour is "
                        f"{int(data.get('hour_utc', QUIZ_DEFAULT_HOUR_UTC)):02d}:00 UTC. "
                        f"set it with /game quiz hour <0–23>.")
            denied = _config_denied()
            if denied is not None:
                return denied
            try:
                hour = int(parts[2])
            except ValueError:
                return "hour must be 0–23 (UTC) — e.g. /game quiz hour 18."
            if not 0 <= hour <= 23:
                return "hour must be 0–23 (UTC)."
            data = store.load(chat_key)
            data["hour_utc"] = hour
            store.save(chat_key, data)
            return (f"🧠 daily quiz moves to {hour:02d}:00 UTC"
                    + (" — and it's on." if data.get("enabled")
                       else " — turn it on with /game quiz on."))
        if sub == "now":
            if player is None:
                return "quiz needs a chat sender — run it where the group plays."
            denied = _config_denied()
            if denied is not None:
                return denied
            data = store.load(chat_key)
            rnd = data.get("round")
            if rnd and not QuizRound.from_dict(rnd).closed:
                round_ = QuizRound.from_dict(rnd)
                return _actionable_or_text(
                    render_quiz_post(round_),
                    quiz_answer_buttons(round_))
            try:
                dealt = deal_quiz_question(
                    db=getattr(self.context, "db", None),
                    group_id=chat_key)
            except Exception as exc:  # noqa: BLE001 - a dead forge never eats the command
                return f"couldn't deal a question right now ({exc})"
            from datetime import datetime, timezone

            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            round_ = QuizRound(
                id=new_short_id(), group_id=chat_key, date=today,
                question=dealt["question"], options=dealt["options"],
                answer=dealt["answer"],
                answer_letter=dealt["answer_letter"],
                category=str(dealt.get("category", "")),
                posted_at=time.time())
            data["round"] = round_.to_dict()
            data["last_posted_date"] = today
            store.save(chat_key, data)
            return _actionable_or_text(
                render_quiz_post(round_),
                quiz_answer_buttons(round_))
        if sub == "answer":
            if player is None:
                return "answer needs a chat sender — say it where the quiz is."
            if len(parts) < 3:
                return "usage: /game quiz answer <letter> — e.g. /game quiz answer B."
            ok, msg = answer_round(
                store, chat_key, self._group_games_name(player),
                parts[2], member_id=getattr(player, "key", ""))
            if ok:
                # tutorial (slice 4): a correct quiz answer is the
                # daily-quiz step, done for real — it completes only
                # when it is the next step. Read back the round's
                # correct map instead of sniffing the message text.
                try:
                    from ...games.onboarding import note_onboarding_action
                    from ...games.progression import award_xp
                    _eng = self._game_engine()
                    _round = (store.load(chat_key) or {}).get("round") or {}
                    if self._group_games_name(player) in (
                            _round.get("correct") or {}):
                        def _reward(_key: str, _xp: int, _coins: int,
                                    _reason: str) -> None:
                            try:
                                award_xp(_eng.store, player, int(_xp),
                                         reason=_reason)
                            except Exception:  # noqa: BLE001
                                pass
                            try:
                                _eng.store.add_coins(
                                    player, int(_coins), reason=_reason)
                            except Exception:  # noqa: BLE001
                                pass
                        _tut = note_onboarding_action(
                            _eng.db, player.key, "daily_quiz",
                            reward_fn=_reward)
                        if _tut.get("ok"):
                            msg += (f"\n📖 tutorial: {_tut['step_id']} "
                                    f"done — +{_tut['xp']} XP, "
                                    f"+{_tut['coins']} 🪙")
                except Exception:  # noqa: BLE001 - quiz never sinks
                    pass
            rows = [[("📊 Season board", "game season")]] \
                if ok else []
            return _actionable_or_text(msg, rows
                                       + self._group_games_home_rows())
        if sub == "submit":
            if player is None:
                return "submit needs a chat sender — say it where the quiz is."
            raw = " ".join(parts[2:]).strip()
            fields = [f.strip() for f in raw.split("|")]
            if len(fields) != 6 or not fields[0] \
                    or any(not f for f in fields[1:5]) \
                    or fields[5] not in fields[1:5]:
                return ("usage: /game quiz submit <question> | <opt1> | "
                        "<opt2> | <opt3> | <opt4> | <answer> — the answer "
                        "must be one of the four options.")
            try:
                from ...games.deepening import save_submission

                save_submission(
                    getattr(self.context, "db", None), "quiz_question",
                    chat_key, player.key,
                    self._group_games_name(player),
                    {"question": fields[0], "options": fields[1:5],
                     "answer": fields[5]})
            except Exception:  # noqa: BLE001
                return "couldn't save that question right now — try again."
            return ("✍️ question banked — it will be dealt to this "
                    "group's daily quiz when its day comes round.")
        if sub == "close":
            denied = _config_denied()
            if denied is not None:
                return denied
            res = close_round(store, chat_key, context=self.context)
            if not res.get("closed"):
                return f"nothing to close ({res.get('reason', 'no open round')})."
            return _actionable_or_text(
                f"📯 quiz closed — the answer was "
                f"{res['answer_letter']}. {res['answer']}\n"
                f"{res['correct']}/{res['answered']} correct"
                + (f" · top scorer: {res['winner']}"
                   if res.get("winner") else "")
                + f" · {res['folded']} result(s) folded into the season board.",
                [[("📊 Season board", "game season")]]
                + self._group_games_home_rows())
        return ("usage: /game quiz [on [hour] · off · hour <0–23> · now · "
                "answer <A–D> · submit <q> | <o1> | <o2> | <o3> | <o4> | "
                "<answer> · close · status]")

    def _control_tournament(self, parts: list, chat_key: str, *,
                            player: Any = None, kind: str = "dm") -> Any:
        from ...games.tournaments import (
            TOURNAMENT_FORMATS,
            cancel_tournament,
            list_tournaments,
            load_tournament,
            new_tournament,
        )

        sub = parts[1].lower() if len(parts) > 1 else "list"
        name = self._group_games_name(player) if player else ""
        # "new" is the alias the games-economy tournament command
        # used — same create path, group-scoped.
        if sub in ("create", "new"):
            if player is None:
                return "tournaments need a chat sender — run it where the group plays."
            if len(parts) < 4:
                return ("usage: /game tournament create <name> <game> [game…] "
                        "[swiss|elimination|round_robin|points] [rounds N] "
                        "[stake N | stake gems N]\n"
                        "e.g. /game tournament create friday trivia wordchain swiss rounds 3")
            engine = self._game_engine()
            tname = parts[2]
            games: list[str] = []
            fmt = "points"
            rounds = 3
            stake = 0
            stake_currency = "coins"
            i = 3
            while i < len(parts):
                tok = parts[i].lower()
                if tok in TOURNAMENT_FORMATS or tok == "roundrobin":
                    fmt = ("round_robin" if tok == "roundrobin" else tok)
                elif tok == "rounds" and i + 1 < len(parts):
                    try:
                        rounds = max(1, int(parts[i + 1]))
                    except ValueError:
                        return "rounds must be a number — e.g. rounds 3."
                    i += 1
                elif tok == "stake" and i + 1 < len(parts):
                    # stake 100 (coins) or stake gems 50 / stake coins 100
                    nxt = parts[i + 1].lower()
                    if nxt in ("coins", "gems") and i + 2 < len(parts):
                        try:
                            stake = max(0, int(parts[i + 2]))
                        except ValueError:
                            return ("stake must be a number — "
                                    "e.g. stake gems 50.")
                        stake_currency = nxt
                        i += 2
                    else:
                        try:
                            stake = max(0, int(parts[i + 1]))
                        except ValueError:
                            return ("stake must be a number of coins — "
                                    "e.g. stake 100.")
                        i += 1
                else:
                    games.append(tok)
                i += 1
            if not games:
                return "a tournament needs at least one game — e.g. trivia."
            unknown = [g for g in games if g not in engine.games]
            if unknown:
                return (f"no such game(s): {', '.join(unknown)}. "
                        f"/game list shows the games that exist.")
            t = new_tournament(tname, games, [], rounds=rounds,
                               stake=stake, format=fmt, group_id=chat_key,
                               stake_currency=stake_currency)
            ok, msg = t.join(name, getattr(player, "key", ""))
            return _actionable_or_text(
                f"🏟️ **{t.name}** is open for signups — {fmt}, "
                f"{rounds} round(s), games: {', '.join(games)}"
                + (f", stake {t.stake_symbol()} {stake} each" if stake else "")
                + f"\n{t.id}\n{msg}\n"
                f"sign up with /game tournament join {t.id}, "
                f"start it with /game tournament start {t.id}.",
                [[("➕ Join", f"game tournament join {t.id}")]]
                + self._group_games_home_rows())
        if sub == "list":
            ts = list_tournaments(active_only=False, group_id=chat_key)
            if not ts:
                return _actionable_or_text(
                    "no tournaments in this group yet.\n"
                    "/game tournament create <name> <game>… — open one.",
                    [[("🏟️ Create", "game tournament create")]]
                    + self._group_games_home_rows())
            lines = ["🏟️ **tournaments in this group**"]
            for t in ts:
                lines.append(f"  • {t.name} ({t.id}) — {t.status} · "
                             f"{len(t.players)} in · round "
                             f"{t.current_round}/{t.rounds}"
                             + (f" · 🏆 {t.winner}"
                                if t.status == "finished" and t.winner
                                else ""))
            return _actionable_or_text(
                "\n".join(lines),
                [[("📊 Standings", "game tournament standings")]]
                + self._group_games_home_rows())
        if sub in ("join", "leave"):
            if player is None:
                return "join needs a chat sender — say it where the tournament is."
            tid = parts[2] if len(parts) > 2 else ""
            t = load_tournament(tid) if tid else None
            if t is None and not tid:
                open_ = [x for x in list_tournaments(group_id=chat_key)
                         if x.status in ("signup", "open")]
                if len(open_) == 1:
                    t = open_[0]
                elif not open_:
                    return ("no tournament is taking signups here — "
                            "open one with /game tournament create.")
                else:
                    return ("several tournaments are open — join one by id:\n"
                            + "\n".join(f"  • {x.name} ({x.id})"
                                        for x in open_))
            if t is None:
                return f"no tournament {tid!r} — check the id with /game tournament list."
            if t.group_id not in ("", chat_key):
                return "that tournament belongs to another group."
            ok, msg = (t.join(name, getattr(player, "key", ""))
                       if sub == "join" else t.leave(name))
            rows = []
            if ok and sub == "join":
                rows = [[("▶️ Start", f"game tournament start {t.id}"),
                         ("📊 Bracket", f"game tournament standings {t.id}")]]
            return _actionable_or_text(msg, rows
                                       + self._group_games_home_rows())
        if sub in ("start", "standings", "bracket", "result", "cancel"):
            tid = parts[2] if len(parts) > 2 else ""
            t = load_tournament(tid) if tid else None
            if t is None and not tid:
                live = [x for x in list_tournaments(group_id=chat_key)
                        if x.status in ("running", "signup", "open")]
                if len(live) == 1:
                    t = live[0]
                elif not live:
                    return ("no live tournament in this group — "
                            "open one with /game tournament create.")
                else:
                    return ("several are live — pick one by id:\n"
                            + "\n".join(f"  • {x.name} ({x.id}) — {x.status}"
                                        for x in live))
            if t is None:
                return f"no tournament {tid!r} — check the id with /game tournament list."
            if t.group_id not in ("", chat_key):
                return "that tournament belongs to another group."
            if sub == "standings" or sub == "bracket":
                if t.status in ("signup", "open"):
                    rows = [[("➕ Join", f"game tournament join {t.id}")]]
                else:
                    rows = [[("📊 Result", f"game tournament result {t.id} ")]]
                return _actionable_or_text(
                    t.bracket_text(), rows + self._group_games_home_rows())
            if sub == "start":
                if t.status not in ("signup", "open"):
                    return f"already {t.status}."
                if len(t.players) < 2:
                    return ("need at least 2 players — more to join first "
                            f"({len(t.players)} in).")
                engine = self._game_engine()
                if t.stake:
                    problems = t.collect_antes(
                        engine.store,
                        chat_key.split(":", 1)[0])
                    if problems:
                        return ("can't start — the stake doesn't clear:\n"
                                + "\n".join(f"  • {p}" for p in problems))
                ok, msg = t.begin()
                if not ok:
                    return msg
                # Slice 40: the round-1 prediction markets open the
                # moment the bracket starts, so spectators can stake
                # before the first match is played.
                try:
                    from ...games.tournament_predictions import (
                        book_for,
                        ensure_open_markets,
                    )
                    ensure_open_markets(book_for(t), t)
                except Exception:  # noqa: BLE001 - markets never block a start
                    _log.debug("tournament prediction markets failed to open",
                               exc_info=True)
                return _actionable_or_text(
                    msg,
                    [[("🎮 Play", f"game {t.game_for_round()}")]]
                    + self._group_games_home_rows())
            if sub == "result":
                if player is None:
                    return "results need a chat sender — report it where the match was played."
                if len(parts) < 4:
                    return ("usage: /game tournament result <id> <winner>\n"
                            "or /game tournament result <id> draw")
                winner_raw = " ".join(parts[3:]).strip()
                if winner_raw.lower() == "draw":
                    return self._tournament_draw(t)
                winner = next((p for p in t.players
                               if p.lower() == winner_raw.lower()), None)
                if winner is None:
                    return (f"{winner_raw!r} isn't in this tournament — "
                            f"players: {', '.join(t.players)}")
                ok, msgs = t.record_result_for(winner)
                if not ok:
                    return "\n".join(msgs)
                return self._tournament_after_result(t, msgs)
            if sub == "cancel":
                # Slice 40: a cancel refunds every collected ante
                # and every open spectator bet before the file goes
                # — a cancelled tournament keeps nobody's stake.
                engine = self._game_engine()
                platform = chat_key.split(":", 1)[0]
                try:
                    from ...games.tournament_predictions import (
                        book_for,
                        refund_open,
                    )
                    book = book_for(t)
                    refunds = refund_open(book, engine.store, platform)
                except Exception:  # noqa: BLE001 - a refund failure is reported, not fatal
                    refunds = ["⚠️ prediction refunds couldn't be checked"]
                ok, msgs = cancel_tournament(
                    t.id, engine.store, platform)
                if not ok:
                    return "\n".join(msgs)
                return "\n".join(list(msgs) + refunds)
        if sub in ("predict", "predictions"):
            return self._control_tournament_predictions(
                sub, parts, chat_key, player=player, kind=kind)
        return ("usage: /game tournament [create <name> <game>… · join [id] · "
                "leave [id] · list · start <id> · standings [id] · "
                "result <id> <winner|draw> · cancel <id> · "
                "predict <id> <player|draw> <stake> [vs <player>] · "
                "predictions [id]]")

    def _control_tournament_predictions(self, sub: str, parts: list,
                                        chat_key: str, *,
                                        player: Any = None,
                                        kind: str = "dm") -> Any:
        """Spectator predictions on a tournament (slice 40).

        ``/game tournament predict <id> <player> <stake>`` — stake
        coins on a player in this round's pairings (the book's
        currency follows the tournament's stake currency when the
        book is born; a free tournament's book is coins).
        ``/game tournament predict <id> draw <stake> vs <player>``
        — stake on a draw in that player's match.
        ``/game tournament predictions [id]`` — open markets, pools,
        implied odds, and the predictor leaderboard.
        """
        from ...games.tournament_predictions import (
            book_for,
            book_text,
            place_prediction,
        )
        from ...games.tournaments import list_tournaments, load_tournament

        tid = parts[2] if len(parts) > 2 else ""
        t = load_tournament(tid) if tid else None
        if t is None and not tid:
            live = [x for x in list_tournaments(group_id=chat_key)
                    if x.status == "running"]
            if len(live) == 1:
                t = live[0]
            elif not live:
                return ("no running tournament in this group — "
                        "predictions open once a tournament starts.")
            else:
                return ("several are running — pick one by id:\n"
                        + "\n".join(f"  • {x.name} ({x.id})"
                                    for x in live))
        if t is None:
            return f"no tournament {tid!r} — check the id with /game tournament list."
        if t.group_id not in ("", chat_key):
            return "that tournament belongs to another group."
        currency = t.stake_currency if t.stake else "coins"
        book = book_for(t, currency=currency)
        engine = self._game_engine()
        platform = chat_key.split(":", 1)[0] or "spine"
        if sub == "predictions":
            return _actionable_or_text(
                book_text(book, t),
                [[("📊 Bracket", f"game tournament standings {t.id}")]]
                + self._group_games_home_rows())
        # predict: <id> <pick…> <stake> | <id> draw <stake> vs <player…>
        if player is None:
            return "predictions need a chat sender — stake where the group plays."
        tail = parts[3:]
        if not tail:
            return ("usage: /game tournament predict <id> <player> <stake>\n"
                    "or: /game tournament predict <id> draw <stake> vs <player>")
        vs = ""
        if tail[0].lower() == "draw":
            if len(tail) < 4 or tail[2].lower() != "vs":
                return ("usage: /game tournament predict <id> draw <stake> "
                        "vs <player>")
            try:
                stake = int(tail[1])
            except ValueError:
                return "the stake must be a number."
            pick = "draw"
            vs = " ".join(tail[3:]).strip()
        else:
            if len(tail) < 2:
                return ("usage: /game tournament predict <id> <player> <stake>")
            try:
                stake = int(tail[-1])
            except ValueError:
                return "the stake must be a number."
            pick = " ".join(tail[:-1]).strip()
        spectator_key = getattr(player, "key", "") or ""
        spectator_name = self._group_games_name(player)
        ok, msg = place_prediction(
            book, engine.store, platform, t, spectator_key,
            spectator_name, pick, stake, vs=vs)
        rows = []
        if ok:
            rows = [[("🔮 Predictions",
                      f"game tournament predictions {t.id}")]]
        return _actionable_or_text(msg, rows
                                   + self._group_games_home_rows())

    def _control_jam(self, parts: list, chat_key: str, *,
                     player: Any = None, kind: str = "dm") -> Any:
        """The invented-game jam (slice 40): submit → vote →
        play-test → promote. A thin command shell over
        ``games.game_jam`` — the rules live there."""
        from ...games.game_jam import (
            GameJam,
            active_jam,
            jam_store,
            new_jam,
            save_jam,
        )
        from ...games.tournaments_seasons import record_season_results

        sub = parts[1].lower() if len(parts) > 1 else "status"
        store = jam_store(self.context)
        jam = active_jam(store, chat_key)
        name = self._group_games_name(player) if player else ""
        member_key = getattr(player, "key", "") or ""

        def _home(extra: list | None = None) -> list:
            return (extra or []) + self._group_games_home_rows()

        if sub == "new":
            if jam is not None:
                return _actionable_or_text(
                    f"a jam is already open here ({jam.id}, {jam.status}) — "
                    f"finish it before opening another.",
                    _home())
            theme = " ".join(parts[2:]).strip()
            jam = new_jam(chat_key, theme)
            save_jam(store, jam)
            return _actionable_or_text(
                f"🎲 **game jam {jam.id}** is open for submissions"
                + (f" — theme: {theme}" if theme else "")
                + "\nsubmit a design with:\n"
                "/game jam submit <name> | <title> | <blurb> | "
                "<min>–<max> players | <setup> | <turn> | <win>",
                [[("🎲 Submit", "game jam submit ")]]
                + self._group_games_home_rows())

        if jam is None:
            return _actionable_or_text(
                "no game jam in this group yet.\n"
                "/game jam new [theme] — open one.",
                [[("🎲 New jam", "game jam new")]]
                + self._group_games_home_rows())

        # A play-test-phase jam re-registers its entries on every
        # command, so a restart mid-phase never strands the games.
        if jam.status == "playtest":
            try:
                jam.register_entries(self._game_engine())
            except Exception:  # noqa: BLE001 - registration never blocks status
                _log.debug("game jam re-register failed", exc_info=True)

        if sub == "status":
            return _actionable_or_text(jam.status_text(), _home())
        if sub == "list":
            past = [GameJam.from_dict(d)
                    for d in store.load_all(chat_key)]
            lines = ["🎲 **game jams in this group**"]
            for j in sorted(past, key=lambda x: x.created_at, reverse=True)[:5]:
                lines.append(f"  • {j.id} — {j.status}"
                             + (f" · theme: {j.theme}" if j.theme else "")
                             + (f" · 🏆 {', '.join(j.promoted)}" if j.promoted else ""))
            return _actionable_or_text("\n".join(lines), _home())
        if sub == "submit":
            if player is None:
                return "submissions need a chat sender — invent where the group plays."
            spec = " ".join(parts[2:]).strip()
            fields = [f.strip() for f in spec.split("|")]
            if len(fields) != 7:
                return ("usage: /game jam submit <name> | <title> | <blurb> | "
                        "<min>–<max> players | <setup> | <turn> | <win>\n"
                        "e.g. /game jam submit wordrace | Word Race | race to "
                        "shout the word | 2–4 | a word is whispered | shout a "
                        "word starting with the last letter | first to 10")
            slug, title, blurb, players, setup, turn, win = fields
            try:
                lo, hi = players.replace("–", "-").split("-", 1)
                min_p, max_p = int(lo), int(hi)
            except ValueError:
                return "players must look like 2–4 (min–max)."
            design = {"name": slug, "title": title, "blurb": blurb,
                      "min_players": min_p, "max_players": max_p,
                      "setup": setup, "turn": turn, "win": win}
            ok, msg = jam.submit(name, design, author_key=member_key)
            if ok:
                save_jam(store, jam)
            return _actionable_or_text(msg, _home())
        if sub == "voting":
            ok, msg = jam.start_voting()
            if ok:
                save_jam(store, jam)
            return _actionable_or_text(msg, _home())
        if sub == "vote":
            if player is None:
                return "voting needs a chat sender — vote where the group plays."
            if len(parts) < 3:
                return "usage: /game jam vote <game name>"
            ok, msg = jam.vote(member_key or name, parts[2].strip(),
                               member_name=name)
            if ok:
                save_jam(store, jam)
            return _actionable_or_text(msg, _home())
        if sub == "playtest":
            if len(parts) >= 4:
                # playtest <slug> <stars> [note…]
                if player is None:
                    return "play-tests need a chat sender."
                try:
                    stars = int(parts[3])
                except ValueError:
                    return "stars must be 1–5."
                note = " ".join(parts[4:]).strip()
                ok, msg = jam.record_playtest(
                    parts[2].strip(), name, stars,
                    player_key=member_key, note=note)
                if ok:
                    save_jam(store, jam)
                return _actionable_or_text(msg, _home())
            ok, msg = jam.start_playtest(self._game_engine())
            if ok:
                save_jam(store, jam)
            return _actionable_or_text(msg, _home())
        if sub in ("promote", "close"):
            engine = self._game_engine()
            platform = chat_key.split(":", 1)[0] or "spine"
            winner = jam.winner()
            ok, msgs = jam.promote(engine.store, platform=platform)
            if ok:
                save_jam(store, jam)
                if winner is not None:
                    try:
                        record_season_results(
                            chat_key, "game_jam",
                            [(str(winner.get("author", "")),
                              str(winner.get("author_key", "")),
                              25, True)],
                            context=self.context)
                    except Exception:  # noqa: BLE001 - a board write never sinks a promotion
                        pass
            return _actionable_or_text("\n".join(msgs), _home())
        return ("usage: /game jam [new [theme] · submit <design> · voting · "
                "vote <name> · playtest [<name> <stars> [note]] · "
                "promote · status · list]")

    def _control_league(self, parts: list, chat_key: str, *,
                        player: Any = None, kind: str = "dm",
                        is_owner: bool = True) -> Any:
        """Seasonal leagues (slice 40): ``math`` delegates to the
        Math Class handler (``/math league`` — same league, same
        store); ``film`` is the weekly VOD league, run here."""
        sub = parts[1].lower() if len(parts) > 1 else "status"
        if sub == "math":
            tail = "league " + " ".join(parts[2:])
            return self._control_math(tail, chat_key, player=player,
                                      kind=kind, is_owner=is_owner)
        if sub != "film":
            return ("usage: /game league math … — the math league "
                    "(/math league … works too)\n"
                    "/game league film [new [weeks] · submit <clip> <game> "
                    "[mistakes] [highlights] · vote <player> · settle · "
                    "standings · close]")
        return self._control_film_league(parts[2:], chat_key,
                                         player=player, kind=kind)

    def _control_film_league(self, args: list, chat_key: str, *,
                             player: Any = None, kind: str = "dm") -> Any:
        """The weekly film league (slice 40): submit a clip, vote,
        settle the week, close the season. Thin shell over
        ``games.leagues.FilmLeague``."""
        from ...games.leagues import (
            league_store,
            load_film_league,
            new_film_league,
            save_film_league,
        )
        from ...games.tournaments import _player_for_key
        from ...games.tournaments_seasons import record_season_results

        store = league_store(self.context)
        sub = args[0].lower() if args else "status"
        rest = args[1:]
        league = load_film_league(store, chat_key)
        name = self._group_games_name(player) if player else ""
        member_key = getattr(player, "key", "") or ""
        platform = chat_key.split(":", 1)[0] or "spine"

        def _home(extra: list | None = None) -> list:
            return (extra or []) + self._group_games_home_rows()

        def _ledger() -> Any:
            engine = self._game_engine()

            def ledger(player_name: str, amount: int,
                       reason: str) -> bool:
                key = (league.members or {}).get(player_name, "")
                if not key:
                    return False
                try:
                    p = _player_for_key(key, platform)
                    engine.store.record_outcome(
                        p, won=True, game="film_league", coins=int(amount))
                    return True
                except Exception:  # noqa: BLE001 - a failed credit is unpaid
                    return False
            return ledger

        def _fold() -> None:
            try:
                rows = league.season_results()
                if rows:
                    record_season_results(chat_key, "film_league", rows,
                                          context=self.context)
            except Exception:  # noqa: BLE001 - a board write never sinks a settle
                pass

        if sub == "new":
            if league is not None and league.status != "finished":
                return _actionable_or_text(
                    "a film league is already open here — "
                    "/game league film status to see it.", _home())
            weeks = 0
            if rest:
                try:
                    weeks = max(0, int(rest[0]))
                except ValueError:
                    return "weeks must be a number — e.g. /game league film new 4."
            league = new_film_league(chat_key, weeks=weeks)
            save_film_league(store, league)
            return _actionable_or_text(
                f"🎬 **film league** — season {league.season_id} is open\n"
                f"submit a clip with /game league film submit <clip> <game> "
                f"[mistakes] [highlights], then vote with "
                f"/game league film vote <player>.",
                _home())
        if league is None:
            return _actionable_or_text(
                "no film league in this group yet.\n"
                "/game league film new [weeks] — open one.",
                [[("🎬 New league", "game league film new")]]
                + self._group_games_home_rows())
        if sub in ("status", "standings"):
            return _actionable_or_text(league.standings_text(), _home())
        if sub == "submit":
            if player is None:
                return "submissions need a chat sender."
            if len(rest) < 2:
                return ("usage: /game league film submit <clip> <game> "
                        "[mistakes] [highlights]\n"
                        "e.g. /game league film submit vod-104 valorant 2 4")
            mistakes = highlights = None
            try:
                if len(rest) >= 3:
                    mistakes = int(rest[2])
                if len(rest) >= 4:
                    highlights = int(rest[3])
            except ValueError:
                return "mistakes and highlights must be numbers."
            ok, msg = league.submit_clip(
                name, rest[0], rest[1], mistakes=mistakes,
                highlights=highlights, member_id=member_key)
            if ok:
                save_film_league(store, league)
            return _actionable_or_text(msg, _home())
        if sub == "vote":
            if player is None:
                return "voting needs a chat sender."
            if not rest:
                return "usage: /game league film vote <player>"
            ok, msg = league.vote(name, " ".join(rest).strip())
            if ok:
                save_film_league(store, league)
            return _actionable_or_text(msg, _home())
        if sub == "settle":
            ok, msgs = league.settle_week()
            if not ok:
                return _actionable_or_text("\n".join(msgs), _home())
            save_film_league(store, league)
            _fold()
            if league.status == "finished":
                payouts = league.close(_ledger())
                save_film_league(store, league)
                _fold()
                msgs.append("🏁 season closed — prizes:")
                for p in payouts:
                    mark = "paid" if p.get("paid") else "BLOCKED (not paid)"
                    msgs.append(f"  • {p['player']} — rank {p['rank']}: "
                                f"🪙 {p['amount']} ({mark})")
            return _actionable_or_text("\n".join(msgs), _home())
        if sub == "close":
            if league.status != "finished":
                return ("the season isn't finished yet — settle the last "
                        "week first.")
            payouts = league.close(_ledger())
            save_film_league(store, league)
            _fold()
            lines = ["🏁 film league season closed — prizes:"]
            for p in payouts:
                mark = "paid" if p.get("paid") else "BLOCKED (not paid)"
                lines.append(f"  • {p['player']} — rank {p['rank']}: "
                             f"🪙 {p['amount']} ({mark})")
            if not payouts:
                lines.append("  (no prizes — nobody scored)")
            return _actionable_or_text("\n".join(lines), _home())
        return ("usage: /game league film [new [weeks] · submit <clip> <game> "
                "[mistakes] [highlights] · vote <player> · settle · "
                "standings · close]")

    def _tournament_draw(self, t: Any) -> Any:
        """Record a draw for the first unplayed pairing this round."""
        from ...games.tournaments import MatchResult

        played: set[tuple[str, str]] = set()
        for m in t.matches:
            if m.get("round") == t.current_round:
                ps = tuple(sorted(m.get("players") or []))
                if len(ps) == 2:
                    played.add(ps)
        for a, b in t.pair_round():
            if b is None or tuple(sorted((a, b))) in played:
                continue
            msgs = t.record_match(MatchResult(
                game=t.game_for_round(), players=[a, b], winner=None))
            return self._tournament_after_result(t, msgs)
        return "every pairing this round already has a result."

    def _tournament_after_result(self, t: Any, msgs: list) -> Any:
        """Post-result rendering: standings, and on finish the
        season fold + pot payout."""
        from ...games.tournaments_seasons import record_season_results

        lines = list(msgs)
        # Slice 40: the recorded match settles its spectator market.
        if t.matches:
            try:
                from ...games.tournament_predictions import (
                    book_for,
                    resolve_match,
                )
                engine = self._game_engine()
                book = book_for(t)
                lines.extend(resolve_match(
                    book, engine.store,
                    t.group_id.split(":", 1)[0] or "spine",
                    t, t.matches[-1]))
            except Exception:  # noqa: BLE001 - predictions never sink a result
                _log.debug("tournament prediction resolve failed",
                           exc_info=True)
        if t.status == "finished" and t.winner:
            try:
                record_season_results(
                    t.group_id, "tournament",
                    [(t.winner, t.members.get(t.winner, ""),
                      int(t.points.get(t.winner, 0)), True)],
                    context=self.context)
            except Exception:  # noqa: BLE001 - a board write never sinks a finish
                pass
            engine = self._game_engine()
            try:
                paid = t.pay_pot(engine.store,
                                 t.group_id.split(":", 1)[0] or "spine")
            except Exception:  # noqa: BLE001 - pot payout is best-effort
                paid = ""
            if paid:
                lines.append(paid)
            lines.append("🏆 folded into the season board — "
                         "/game season to see it.")
            return _actionable_or_text(
                "\n".join(lines),
                [[("🏆 Season board", "game season")]]
                + self._group_games_home_rows())
        return _actionable_or_text(
            "\n".join(lines) + f"\n{t.bracket_text()}",
            [[("📊 Bracket", f"game tournament standings {t.id}")]]
            + self._group_games_home_rows())

    def _control_async_game(self, game: str, parts: list, chat_key: str,
                            *, player: Any = None,
                            kind: str = "dm",
                            message: Any = None) -> Any:
        """The multi-day async games: mystery | hunt | election.

        ``message`` is the live inbound ChatMessage when the
        command arrived with one (Telegram/WhatsApp); its media
        attachments ride along for commands that take evidence —
        a scavenger photo proof is the attachment, not a typed id.
        """
        from ...games.tournaments_seasons import (
            ElectionGame,
            MurderMysteryGame,
            ScavengerHuntGame,
            active_async_game,
            async_settle_results,
            async_store,
            record_season_results,
            rehydrate_async_game,
            save_async_game,
        )

        _KEYS = {"mystery": "murder_mystery", "hunt": "scavenger_hunt",
                 "election": "election"}
        _TITLES = {"mystery": "🕵️ murder mystery",
                   "hunt": "🧭 scavenger hunt", "election": "🗳️ election"}
        key = _KEYS[game]
        title = _TITLES[game]
        sub = parts[1].lower() if len(parts) > 1 else "status"
        store = async_store(self.context)
        name = self._group_games_name(player) if player else ""

        def _settle(obj: Any) -> str:
            results = async_settle_results(obj)
            if not results:
                return ""
            name0, mid0, pts0, won0 = results[0]
            if not mid0 and player is not None and name0 == name:
                # The settler IS the winner: their own id is on
                # file right here, even if the game never recorded
                # it (a winner who never joined — an election
                # winner nominated by someone else, say).
                mid0 = str(getattr(player, "key", "") or "")
                results = [(name0, mid0, pts0, won0)]
            try:
                record_season_results(chat_key, key, results,
                                      context=self.context)
            except Exception:  # noqa: BLE001 - never sink the finish
                return ""
            line = (f"\n🏆 {results[0][0]} takes "
                    f"+{results[0][2]} season pts.")
            # murder mystery: a solve raises the solver's detective
            # rating — the standing that /game mystery status shows.
            if key == "murder_mystery" and results[0][1]:
                try:
                    from ...games.deepening import record_mystery_win

                    det = record_mystery_win(
                        getattr(self.context, "db", None), results[0][1])
                    line += (f"\n🕵️ {results[0][0]}'s detective rating: "
                             f"{det['rating']} ({det['wins']} solves) — "
                             f"{det['rank']}.")
                except Exception:  # noqa: BLE001 - rating never sinks a settle
                    pass
            if not results[0][1]:
                # Loud, at settle time, in the group: the points
                # are on the board, but the season prize has no
                # payable identity to go to. Never a silent
                # unpaid prize at the quarter close — and the
                # prize still lands later: once the winner plays
                # any /game command, the tick's payout overlay
                # picks the id up and pays on the next run.
                line += (f"\n⚠️ {results[0][0]} has no member id on "
                         f"file, so the season prize can't be paid to "
                         f"them when the season closes — once they've "
                         f"played any /game command, the prize lands "
                         f"on the next season payout.")
                _log.warning("async game %s in %s settled with no member "
                             "id for winner %s", key, chat_key,
                             results[0][0])
            return line

        def _status_text(obj: Any) -> str:
            if obj is None:
                return (f"no {title} is running in this group.\n"
                        f"/game {game} start — open one.")
            return obj.status()

        if sub == "status":
            state = active_async_game(store, chat_key, key)
            obj = rehydrate_async_game(state) if state is not None else None
            text = _status_text(obj)
            # murder mystery: show the group's detective ratings —
            # every member who has ever solved one, best first.
            if game == "mystery" and obj is not None:
                try:
                    from ...games.deepening import detective_rank, duel_rating

                    members = dict(getattr(obj.state, "members", None)
                                   or {})
                    rows = []
                    for pname, mid in members.items():
                        if not mid:
                            continue
                        det = duel_rating(
                            getattr(self.context, "db", None), mid,
                            "mystery")
                        if det["wins"]:
                            rows.append((det["rating"], pname,
                                         det["wins"]))
                    if rows:
                        rows.sort(reverse=True)
                        lines = ["🕵️ detective ratings:"]
                        for rating, pname, wins in rows:
                            lines.append(
                                f"  {pname} — {rating} "
                                f"({wins} solve{'s' if wins != 1 else ''}) "
                                f"· {detective_rank(rating)}")
                        text = text + "\n" + "\n".join(lines)
                except Exception:  # noqa: BLE001
                    pass
            rows = self._async_rows(game, obj is not None)
            return _actionable_or_text(text, rows)
        if sub == "start":
            if player is None:
                return "starting needs a chat sender — run it where the group plays."
            state = active_async_game(store, chat_key, key)
            if state is not None:
                obj = rehydrate_async_game(state)
                return _actionable_or_text(
                    f"a {title} is already running here:\n{obj.status()}",
                    self._async_rows(game, True))
            if game == "mystery":
                obj = MurderMysteryGame(chat_key, [])
            elif game == "hunt":
                tail = " ".join(parts[2:]).strip()
                items = [i.strip() for i in tail.split(",")
                         if i.strip()] or None
                obj = ScavengerHuntGame(chat_key, [name], items=items,
                                        members={name: getattr(player, "key", "")})
            else:
                office = " ".join(parts[2:]).strip() or "mayor"
                obj = ElectionGame(chat_key, [name], office=office,
                                   members={name: getattr(player, "key", "")})
            save_async_game(store, obj)
            if game == "mystery":
                text = ("🕵️ a murder mystery is open for signups — "
                        "join with /game mystery join, then the group "
                        "begins it with /game mystery begin.")
            elif game == "hunt":
                items = ", ".join(obj.state.state["items"])
                text = (f"🧭 scavenger hunt is on! Find: {items}.\n"
                        f"join with /game hunt join, report finds with "
                        f"/game hunt found <item> <proof> — attach a "
                        f"photo/voice note, or describe the find in "
                        f"words naming the thing (a bare claim doesn't "
                        f"count).\n"
                        f"📸 photo proof: send the find as "
                        f"`/game hunt found <item> photo:<photo-id>` — "
                        f"one photo proves one find (hash-checked, no "
                        f"re-use), verified photos score +5. "
                        f"verify mode is '{obj.verify_mode()}' — "
                        f"/game hunt verify confirm makes photo finds "
                        f"wait for an admin to confirm them.")
            else:
                text = (f"🗳️ election for "
                        f"{obj.state.state['office']} is open — nominate "
                        f"with /game election nominate <name>.\n"
                        f"🏛️ the office carries real powers — "
                        f"/game election offices lists them; the winner "
                        f"holds a {obj.state.state['term_days']}-day term "
                        f"and can enact policies that move the group "
                        f"economy.")
            return _actionable_or_text(
                text, self._async_rows(game, True))
        if sub == "join":
            if player is None:
                return "join needs a chat sender — say it where the game is."
            state = active_async_game(store, chat_key, key)
            if state is None:
                return f"no {title} is open — start one with /game {game} start."
            obj = rehydrate_async_game(state)
            if game == "mystery":
                ok, msg = obj.add_player(name, getattr(player, "key", ""))
            elif game == "hunt":
                ok, msg = obj.add_player(name, getattr(player, "key", ""))
            else:
                ok, msg = obj.add_player(name, getattr(player, "key", ""))
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(msg, self._async_rows(game, True))
        # The offices catalogue needs no live game — it is the menu
        # players read before opening an election.
        if game == "election" and sub == "offices":
            from ...games.tournaments_seasons import offices_text
            return _actionable_or_text(
                offices_text(), self._async_rows(game, False))
        # The rest need a live game — except the election's holder
        # verbs (policy / revoke / policies / recall / term), which
        # act on the seated holder of the latest election, closed
        # included: a closed election is terminal history, and the
        # holder it seated is exactly who those verbs address.
        _holder_verbs = ("policy", "revoke", "policies", "recall",
                         "impeach", "term")
        state = active_async_game(store, chat_key, key)
        if state is None and game == "election" and sub in _holder_verbs:
            from ...games.tournaments_seasons import latest_async_game

            state = latest_async_game(store, chat_key, key)
        if state is None:
            return f"no {title} is running — start one with /game {game} start."
        obj = rehydrate_async_game(state)
        if game == "mystery":
            if sub == "begin":
                ok, msg = obj.begin()
                if ok:
                    save_async_game(store, obj)
                return _actionable_or_text(msg, self._async_rows(game, True))
            if sub == "clue":
                ok, msg = obj.reveal_clue()
                if ok:
                    save_async_game(store, obj)
                return _actionable_or_text(
                    msg + f"\n{obj.status()}",
                    [[("🔍 Another clue", "game mystery clue")]]
                    + self._group_games_home_rows())
            if sub == "accuse":
                if player is None:
                    return "accusations need a chat sender."
                if len(parts) < 3:
                    return "usage: /game mystery accuse <name>"
                suspect_raw = " ".join(parts[2:]).strip()
                suspect = next((p for p in obj.state.players
                                if p.lower() == suspect_raw.lower()), None)
                if suspect is None:
                    return (f"{suspect_raw!r} isn't playing — players: "
                            f"{', '.join(obj.state.players)}")
                ok, msg = obj.accuse(name, suspect,
                                     member_id=getattr(player, "key", ""))
                save_async_game(store, obj)
                if obj.state.phase == "solved":
                    msg += _settle(obj)
                return _actionable_or_text(
                    msg, self._async_rows(game, True))
            return ("usage: /game mystery [start · join · begin · clue · "
                    "accuse <name> · status]")
        if game == "hunt":
            if sub == "found":
                if player is None:
                    return "finds need a chat sender."
                if len(parts) < 3:
                    return ("usage: /game hunt found <item> <proof> — "
                            "proof is a photo/voice note, or words "
                            "naming the thing you found. Photo proof: "
                            "attach the photo to the command "
                            "(/game hunt found <item>), or type "
                            "/game hunt found <item> photo:<photo-id>.")
                tail = " ".join(parts[2:]).strip()
                # longest item first: the item is a prefix of the
                # tail, everything after it is the proof text.
                item = None
                proof = ""
                for cand in sorted(obj.state.state["items"],
                                   key=len, reverse=True):
                    if tail.lower() == cand.lower():
                        item, proof = cand, ""
                        break
                    if tail.lower().startswith(cand.lower() + " "):
                        item = cand
                        proof = tail[len(cand):].strip()
                        break
                if item is None:
                    return (f"{tail!r} isn't on the hunt list — "
                            f"items: {', '.join(obj.state.state['items'])}")
                # photo proof: `photo:<id>` carries the photo's id
                # as the dedup hash — the game layer rejects a
                # re-used photo outright. An ATTACHED photo beats a
                # typed token: the caption names the item, the
                # attachment is the evidence — its bytes hash when
                # the file is already on disk (Telegram download /
                # WhatsApp bridge), else the file-id hash.
                proof_kind = "text"
                photo_hash = None
                photo_file_id = None
                if proof.lower().startswith("photo:"):
                    proof_kind = "photo"
                    photo_hash = proof[6:].strip() or None
                    proof = photo_hash or ""
                attached_fid, attached_hash = _attached_photo(message)
                if attached_fid or attached_hash:
                    proof_kind = "photo"
                    photo_file_id = attached_fid or None
                    if attached_hash:
                        photo_hash = attached_hash
                    if not proof:
                        proof = attached_fid or ""
                ok, msg = obj.submit(name, item, proof=proof,
                                     member_id=getattr(player, "key", ""),
                                     proof_kind=proof_kind,
                                     photo_hash=photo_hash,
                                     photo_file_id=photo_file_id)
                save_async_game(store, obj)
                if obj.state.phase == "finished":
                    msg += _settle(obj)
                return _actionable_or_text(
                    msg + f"\n{obj.status()}",
                    self._async_rows(game, True))
            if sub == "pending":
                pend = obj.pending_list()
                if not pend:
                    text = "no photo finds are waiting for confirm."
                else:
                    lines = ["📸 photo finds awaiting an admin:"]
                    for rec in pend:
                        tag = str(rec.get("photo_hash") or "")[:12]
                        fid = str(rec.get("photo_file_id") or "")
                        extra = f" · photo {tag}" if tag else ""
                        if fid:
                            extra += (f" · file_id {fid[:24]}…"
                                      if len(fid) > 24
                                      else f" · file_id {fid}")
                        lines.append(
                            f"  • {rec['player']} — {rec['item']!r}{extra} "
                            f"(/game hunt confirm {rec['player']} "
                            f"{rec['item']})")
                    text = "\n".join(lines)
                return _actionable_or_text(
                    text, self._async_rows(game, True))
            if sub in ("confirm", "reject"):
                if player is None:
                    return "confirms need a chat sender."
                if len(parts) < 4:
                    return (f"usage: /game hunt {sub} <player> <item>")
                target_player = parts[2]
                target_item = " ".join(parts[3:]).strip()
                ok, msg = obj.confirm(name, target_player, target_item,
                                      approve=(sub == "confirm"))
                if ok:
                    save_async_game(store, obj)
                if obj.state.phase == "finished":
                    msg += _settle(obj)
                return _actionable_or_text(
                    msg + f"\n{obj.status()}",
                    self._async_rows(game, True))
            if sub == "scores":
                rows = obj.scores()
                if not rows or not any(s for _, s in rows):
                    text = "no finds yet — nobody has scored."
                else:
                    lines = ["🏆 hunt scores (10/find · +5 first · "
                             "+5 photo-verified):"]
                    for pname, pts in rows:
                        found_n = len(obj.state.state.get(
                            "found", {}).get(pname, []))
                        lines.append(f"  • {pname} — {pts} pts "
                                     f"({found_n} finds)")
                    text = "\n".join(lines)
                return _actionable_or_text(
                    text, self._async_rows(game, True))
            if sub == "verify":
                if player is None:
                    return "verify mode needs a chat sender."
                if len(parts) < 3:
                    return ("usage: /game hunt verify <auto|confirm> — "
                            f"current: {obj.verify_mode()}")
                ok, msg = obj.set_verify_mode(name, parts[2])
                if ok:
                    save_async_game(store, obj)
                return _actionable_or_text(msg, self._async_rows(game, True))
            if sub == "admin":
                if player is None:
                    return "admins need a chat sender."
                if len(parts) < 3:
                    return "usage: /game hunt admin <name>"
                ok, msg = obj.add_admin(name, " ".join(parts[2:]).strip())
                if ok:
                    save_async_game(store, obj)
                return _actionable_or_text(msg, self._async_rows(game, True))
            return ("usage: /game hunt [start [item, …] · join · "
                    "found <item> <proof> · confirm <player> <item> · "
                    "reject <player> <item> · pending · scores · "
                    "verify <auto|confirm> · admin <name> · status]")
        # election
        if sub == "nominate":
            if player is None:
                return "nominations need a chat sender."
            if len(parts) < 3:
                return "usage: /game election nominate <name>"
            ok, msg = obj.nominate(name, " ".join(parts[2:]).strip(),
                                   member_id=getattr(player, "key", ""))
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(msg, self._async_rows(game, True))
        if sub == "open":
            ok, msg = obj.open_voting()
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(msg, self._async_rows(game, True))
        if sub == "vote":
            if player is None:
                return "votes need a chat sender."
            if len(parts) < 3:
                return "usage: /game election vote <name>"
            cand_raw = " ".join(parts[2:]).strip()
            cand = next((c for c in obj.state.state["candidates"]
                         if c.lower() == cand_raw.lower()), None)
            if cand is None:
                return (f"{cand_raw!r} isn't a candidate — candidates: "
                        f"{', '.join(obj.state.state['candidates'])}")
            ok, msg = obj.vote(name, cand,
                               member_id=getattr(player, "key", ""))
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(msg, self._async_rows(game, True))
        if sub == "close":
            ok, msg = obj.close()
            if ok:
                save_async_game(store, obj)
            if obj.state.phase == "closed":
                msg += _settle(obj)
            return _actionable_or_text(msg, self._async_rows(game, True))
        if sub == "policies":
            live = obj.active_policies()
            lines = [obj.term_status()]
            if not live:
                lines.append("no policies are live right now.")
            else:
                lines.append("📜 live policies:")
                for rec in live:
                    from ...games.tournaments_seasons import POLICIES
                    spec = POLICIES.get(str(rec.get("slug") or ""), {})
                    lines.append(
                        f"  • {rec.get('slug')} — {spec.get('blurb', '')} "
                        f"(by {rec.get('by')} · {rec.get('office')})")
            return _actionable_or_text(
                "\n".join(lines), self._async_rows(game, True))
        if sub == "term":
            return _actionable_or_text(
                obj.term_status(), self._async_rows(game, True))
        if sub == "policy":
            if player is None:
                return "policies need a chat sender."
            if len(parts) < 3:
                return ("usage: /game election policy <slug> [days] — "
                        "see /game election offices")
            days = None
            if len(parts) >= 4 and parts[3].strip().isdigit():
                days = int(parts[3].strip())
            ok, msg = obj.enact_policy(name, parts[2], duration_days=days)
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(
                msg + f"\n{obj.status()}", self._async_rows(game, True))
        if sub == "revoke":
            if player is None:
                return "revokes need a chat sender."
            if len(parts) < 3:
                return "usage: /game election revoke <slug>"
            ok, msg = obj.revoke_policy(name, parts[2])
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(
                msg + f"\n{obj.status()}", self._async_rows(game, True))
        if sub in ("recall", "impeach"):
            if player is None:
                return "recalls need a chat sender."
            if len(parts) >= 3 and parts[2].lower() in ("yes", "no"):
                ok, msg = obj.recall_vote(name, parts[2].lower() == "yes")
                if ok:
                    save_async_game(store, obj)
                return _actionable_or_text(
                    msg + f"\n{obj.status()}", self._async_rows(game, True))
            if len(parts) >= 3:
                return ("usage: /game election recall [yes|no] — "
                        "bare /game election recall opens one")
            ok, msg = obj.start_recall(name)
            if ok:
                save_async_game(store, obj)
            return _actionable_or_text(
                msg + f"\n{obj.status()}", self._async_rows(game, True))
        return ("usage: /game election [start [office] · nominate <name> · "
                "open · vote <name> · close · offices · policy <slug> "
                "[days] · revoke <slug> · policies · recall [yes|no] · "
                "term · status]")

    def _async_rows(self, game: str, live: bool) -> list:
        """The action buttons for an async game's screens — one per
        thing on the screen, plus the Home row back to the menu."""
        if game == "mystery":
            rows = [[("➕ Join", "game mystery join"),
                     ("▶️ Begin", "game mystery begin")],
                    [("🔍 Clue", "game mystery clue"),
                     ("📋 Status", "game mystery status")]]
        elif game == "hunt":
            rows = [[("➕ Join", "game hunt join"),
                     ("📋 Status", "game hunt status")],
                    [("📸 Pending", "game hunt pending"),
                     ("🏆 Scores", "game hunt scores")]]
        else:
            rows = [[("🗳️ Nominate", "game election nominate "),
                     ("🗳️ Vote", "game election vote ")],
                    [("▶️ Open voting", "game election open"),
                     ("🏁 Close", "game election close")],
                    [("🏛️ Offices", "game election offices"),
                     ("📜 Policies", "game election policies")],
                    [("⚠️ Recall", "game election recall"),
                     ("⏳ Term", "game election term")]]
        if not live:
            rows = [[("▶️ Start", f"game {game} start")]]
        return rows + self._group_games_home_rows()

    def _control_game(self, tail: str, chat_key: str, *,
                       player: Any = None, kind: str = "dm",
                       is_owner: bool = True,
                       is_group_admin: bool | None = None,
                       message: Any = None) -> str:
        from ..features import feature_enabled

        _log.debug("_control_game: tail=%r, chat_key=%s, player=%s, kind=%s",
                  tail, chat_key, player, kind)
        if not feature_enabled(self.context, "games"):
            _log.debug("games feature is disabled")
            return "games are off. /features games on"
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else ""
        # direct-command aliases: /quizduel starts the quiz duel.
        try:
            from ...social.chat.control import GAME_ALIASES
            verb = GAME_ALIASES.get(verb, verb)
        except Exception:  # noqa: BLE001 - no aliases, no mapping
            pass
        _log.debug("_control_game: verb=%r", verb)
        if verb == "math":
            # Math Class is a standalone handler, not an engine game —
            # it never entered engine.list_games(). Delegate with the
            # rest of the tail. A None return means the DM-outsider gate
            # fired (conversation only); surface the honest redirect.
            res = self._control_math(" ".join(parts[1:]), chat_key,
                                     player=player, kind=kind,
                                     is_owner=is_owner)
            if res is None:
                return ("Math Class is a group game — play it in a group "
                        "with /math.")
            return res
        if str(kind).lower() == "group" \
                and self._group_system_blocked(chat_key) \
                and not (verb in {"quit", "resign"} and is_owner):
            # §33: ENGINE games are bot-system play — they start
            # only in claimed rooms.  (Math Class above keeps its
            # own social gate: public games for outsiders in
            # groups is its pinned product behavior, and its
            # purse never touches the group ledger — the coin
            # sink into the group purse is claim-gated in the
            # surface.)
            #
            # Owner-terminating verbs are exempt from the gate:
            # an owner /game quit in a blocked group must REACH
            # the runtime that owns the live room and end it —
            # the gate firing first was the trap that left the
            # game playing while the owner was refused twice.
            # Non-owners still meet the gate (see the pin).
            return ("games aren't running in this group — my "
                    "bot systems only play where my bot "
                    "operates, or where the owner has "
                    "designated the room.")
        engine = self._game_engine()
        live = engine.live(chat_key)
        _log.debug("_control_game: live=%s", live)

        if verb in {"", "list", "help"}:
            lines = []
            if live is not None:
                lines.append(
                    f"live game: {live.game} — send your move (or /game quit)")
            # A waiting lobby (A5: mafia holding for humans) is live
            # state too — the list says so, with the join line, so
            # the table fills instead of looking empty.
            _lobby_fn = getattr(engine, "lobby", None)
            if _lobby_fn is not None:
                _lobby = _lobby_fn(chat_key)
                if _lobby is not None:
                    lines.append(engine._lobby_line(
                        engine.games[_lobby.game], len(_lobby.humans)))
            lines.append(engine.list_games())
            lines.append("  /game <name> — start · /game rematch [easy|normal|hard|expert] — run it back")
            lines.append("  /game <name> [easy|normal|hard|expert] — AI/puzzle difficulty")
            lines.append("  /game <name> [daily|timed|<variant>] — modes & mastery unlocks")
            lines.append("  /duel = quiz duel (/quizduel) · /pvp = combat duel · /math duel = maths duel · /arena = content arena, /game arena = combat arena")
            lines.append("  /game quests [game] — this season's per-game quests · /game reclaim — take back a stale table · /game nudge — remind a waiting lobby")
            lines.append("  /mastery — your per-game mastery tiers")
            lines.append("  /game invite <game> [who] · /game accept <code> — DM duels")
            lines.append("  /game relay — live DM-to-DM connection status")
            lines.append("  /pvp · /pvp @user — 1v1 PvP lobby or DM-to-DM challenge")
            lines.append("  /arena challenge @user · /arena raid — same, arena-branded")
            lines.append("  /raid — team up against the raid boss")
            lines.append("  duel moves: attack · focus · fury · defend · potion · "
                         "skill <name> · combo <a> + <b> · item <gear|potion|shield>")
            lines.append("  /gift @user 100 — gift coins · /gift @user <gear|item>")
            lines.append("  /gift confirm · /gift cancel · /gift history")
            lines.append("  /game stats [name] · /game balance · /game shop · "
                         "/game leaderboard")
            lines.append("  /game analysis [name] — your full gameplay record: "
                         "wins, losses, fight patterns")
            lines.append("  /game fair — provable-fairness status · "
                         "/game seed <word> — your entropy for fair tables")
            lines.append("  /game events — this week's season & bonuses")
            lines.append("  /game season — this quarter's group season board & prizes")
            lines.append("  /game quiz — the daily group quiz (on/off/hour/now/answer)")
            lines.append("  /game tournament — brackets: create · join · start · result")
            lines.append("  /game mystery · /game hunt · /game election — multi-day group games")
            lines.append("  /game queue <game> — matchmaking: get paired for a duel")
            lines.append("  /game ratings [game] — the ELO boards")
            lines.append("  /game delete — delete your profile (48h to undo)")
            # Buttons authored from THIS chat's live state + the
            # actions the list itself documents (presentation
            # build): a live room offers its own rematch/quit;
            # the boards and lobby are one tap from here.
            from ...social.chat.expression import buttons_from_spec
            from ...social.chat.tgbot_buttons import actionable
            spec = []
            if live is not None:
                spec.append([("rematch", "Rematch", "game rematch"),
                             ("quit", "Quit game", "game quit")])
            # The list's OWN buttons (owner order 2026-12-07): one
            # per game — tap a game, start it. The whole catalogue
            # (B3: ``_all_game_names`` — every group tuple filtered
            # to the live engine, invented games appended), packed
            # 2-per-row (the menu grid rule: categories sit side by
            # side, never one stretched line each).
            _starts = [(f"🎲 {name}", f"game {name}")
                       for name in _all_game_names(engine)]
            spec.extend(_starts[i:i + 2]
                        for i in range(0, len(_starts), 2))
            spec.append([("leaderboard", "Leaderboard",
                          "game leaderboard"),
                         ("status", "My stats", "game stats")])
            spec.append([("pvp", "PvP lobby", "pvp"),
                         ("events", "Events", "game events")])
            spec.append([("quiz", "Daily quiz", "game quiz"),
                         ("tournament", "Tournament", "game tournament")])
            spec.append([("jam", "Game jam", "game jam"),
                         ("league", "Leagues", "game league")])
            rows = buttons_from_spec(spec)
            return actionable("\n".join(lines), rows)
        if verb == "quit":
            # capture the relay (if any) BEFORE quitting — the engine
            # tears it down, and the opponent deserves to hear about it
            relay = self._game_relay()
            doomed = relay.get_relay_for_chat(chat_key)
            # mint the rematch invite BEFORE the relay closes (it needs
            # the room to exist)
            rematch = (relay.rematch_invite(chat_key)
                       if doomed is not None else None)
            out = engine.quit(chat_key)
            if doomed is not None:
                who = player.name if player is not None else "your opponent"
                msg = (f"🏁 {who} closed the {doomed.game_name} duel.")
                relay_buttons = None
                if rematch is not None:
                    msg += (f"\n🔁 rematch? /game accept {rematch.code} "
                            f"(1 hour)")
                    # The button carries THIS invite's code — it
                    # exists exactly because this duel just ended.
                    from ...social.chat.expression import buttons_from_spec

                    relay_buttons = buttons_from_spec(
                        [[("rematch", "Rematch — accept",
                           f"game accept {rematch.code}")]])
                self._relay_send(doomed.other_chat(chat_key), msg,
                                 buttons=relay_buttons)
            # A quit that settled a live table leaves a final card
            # in the output: return it as plain text, exactly like
            # the move path, so the funnel derives the full strip
            # (Rematch / Leaderboard / View titles / Equip /
            # Profile) from the card head instead of this verb's
            # Play + My stats fallback. A quit with no game live
            # ("no game is live here") derives nothing and keeps
            # the fallback.
            text = "\n".join(out)
            from ...social.chat.tgbot_buttons import buttons_for_text
            if buttons_for_text(text) is not None:
                return text
            return _actionable_or_text(
                text,
                [[("🎮 Play", "game list"),
                  ("📊 My stats", "game stats")]])
        if verb == "move":
            # /game move <revision> <text…> — the fenced action path
            # the live table's buttons release (cardtap → this
            # verb): the engine refuses a superseded revision, a
            # non-player, and an out-of-turn move, by identity.
            if len(parts) < 3:
                return "usage: /game move <table revision> <move>"
            try:
                revision = int(parts[1])
            except ValueError:
                return ("that move's table revision isn't a number "
                        "— the table has moved on.")
            mover = player
            if mover is None and str(kind).lower() == "dm":
                mover = self._game_player_for_key(chat_key)
            if mover is None:
                return ("i couldn't tell who you are in this chat, "
                        "so the move didn't register.")
            out = engine.move_fenced(chat_key, " ".join(parts[2:]),
                                     mover, revision=revision,
                                     kind=kind)
            text = "\n".join(out.messages) or "…"
            rows = _game_live_move_rows(engine, chat_key, mover)
            if rows is None:
                return text
            return _actionable_or_text(text, rows)
        if verb == "resign":
            # /game resign — an explicit, recorded loss (the engine
            # also takes /resign as an in-game command).
            resigner = player
            if resigner is None and str(kind).lower() == "dm":
                resigner = self._game_player_for_key(chat_key)
            if resigner is None:
                return ("i couldn't tell who you are in this chat, "
                        "so the resignation didn't register.")
            text = "\n".join(engine.move(
                chat_key, "/resign", resigner, kind=kind)) or "…"
            rows = _game_live_move_rows(engine, chat_key, resigner)
            if rows is None:
                return text
            return _actionable_or_text(text, rows)
        if verb == "replay":
            # the last finished game here, replayed from its real
            # event record — never a regenerated story.
            return engine.replay_text(chat_key) or (
                "no finished game here yet — a replay is built "
                "from a game's record once it ends.")
        if verb == "table":
            if live is None:
                return "no game is live here."
            self._game_table_sink(live, "sync")
            from ...games.table import build_table_card
            from ...social.chat.living_cards import render_card

            card = build_table_card(engine, live)
            text = render_card(card, live.platform).text
            # The table render declares the table's own rows —
            # the card's convention, Resign included, no viewer
            # gate: the card is the shared table, anyone at it
            # may tap.
            rows = _game_live_move_rows(
                engine, chat_key, exit_cmd="game resign",
                exit_label="Resign")
            if rows is None:
                return text
            return _actionable_or_text(text, rows)
        if verb == "rematch":
            # /game rematch [easy|normal|hard|expert] — same difficulty
            # words as the start path, default "normal" (unchanged).
            difficulty = next(
                (w for w in (p.lower() for p in parts[1:])
                 if w in ("easy", "normal", "hard", "expert")),
                "normal")
            # A slots rematch re-opens the table whose settled
            # result is the session message: the card must not post
            # beside the rematch render (see _muted_table_card).
            # The game is read BEFORE rematching — the fresh room
            # has not started yet. A minimal engine without the
            # accessor simply never mutes (the old behaviour).
            last_game = getattr(engine, "last_game_name", None)
            is_slots = (callable(last_game)
                        and last_game(chat_key) == "slots")
            mute = getattr(self, "_muted_table_card", None)
            ctx = (mute(when=is_slots) if callable(mute)
                   else nullcontext())
            with ctx:
                room, msgs = engine.rematch(
                    chat_key, difficulty=difficulty)
            if room is not None and room.game == "slots":
                # The rematch render belongs to the slots session:
                # declared as one, a tap on the settled result EDITS
                # that message into the new table (the funnel's tap
                # rule), and a typed rematch edits it too when the
                # session is on record.
                from ...social.chat.tgbot_buttons import actionable

                return actionable("\n".join(msgs), [], session="slots",
                                  session_edit=True)
            text = "\n".join(msgs)
            if room is None:
                return text
            return _actionable_or_text(
                text, _game_start_rows(text))
        if verb in {"leaderboard", "board", "ranks"}:
            if str(kind).lower() == "group":
                # Per-group board: the season board (this quarter)
                # plus the all-time board — both are group-scoped by
                # construction (the season store records results per
                # group). The global ledger board below has no room
                # attribution and stays the DM view.
                from ...games.tournaments_seasons import (
                    current_all_time,
                    current_season,
                )

                season, board = current_season(
                    chat_key, context=self.context)
                all_time = current_all_time(
                    chat_key, context=self.context)
                lines = ["🏆 **this group's leaderboard**"]
                lines.append(f"season {season['id']} — quarterly "
                             f"(ranks 1–3 win coins when it closes):")
                srows = board.standings()
                if srows:
                    for row in srows[:10]:
                        lines.append(
                            f"  {row['rank']}. {row['player']} — "
                            f"{row['points']} pts · {row['wins']}W / "
                            f"{row['games']}G")
                else:
                    lines.append("  no results yet this season.")
                lines.append("all-time in this group:")
                arows = all_time.standings()
                if arows:
                    for row in arows[:10]:
                        lines.append(
                            f"  {row['rank']}. {row['player']} — "
                            f"{row['points']} pts · {row['wins']}W / "
                            f"{row['games']}G")
                else:
                    lines.append("  no results yet — finish any group "
                                 "game to open the board.")
                return _actionable_or_text(
                    "\n".join(lines),
                    [[("🎮 Play", "game list"),
                      ("🏆 Season", "game season")]]
                    + self._group_games_home_rows())
            game = parts[1].lower() if len(parts) > 1 else ""
            # Prefer the live sender name over the stale stored DB name for
            # the requester's own row (same pattern as _profile_line).
            overrides: dict[str, str] = {}
            if player is not None:
                live = (getattr(player, "name", "") or "").strip()
                if live:
                    overrides[player.key] = live
            # The board rides the stats live session with the profile
            # and analysis: one message for the whole stats ↔ profile
            # ↔ analysis ↔ board cluster, edited in place per tap.
            # Back goes where the user came from: the profile hub.
            # The text itself is platform-shaped (A2): WhatsApp gets
            # the WA leaderboard renderer over the same entries.
            _board_session = (
                _STATS_SESSION if _edits_in_place(player) else "")
            return _actionable_or_text(
                _leaderboard_text(engine, game, overrides, chat_key),
                [[("🎮 Play", "game list"),
                  ("📊 My stats", "game stats")],
                 [("↩️ Back", "game profile")]],
                session=_board_session,
                session_edit=bool(_board_session))
        if verb == "profile":
            from ...games.players import render_full_profile
            from ...games.titles import TitleStore
            # The profile is the stats flow's second view: reached
            # from the stats sheet's Profile button, it EDITS that
            # same live message on Telegram (one message for the
            # stats ↔ profile navigation) and carries the way back.
            # Elsewhere today's plain reply, buttons unchanged
            # apart from the added back row.
            _profile_rows = [[("⚔️ Arena", "game arena"),
                              ("🛒 Shop", "game shop"),
                              ("🏆 Leaderboard", "game leaderboard")],
                             [("📊 My stats", "stats"),
                              ("📊 Analysis", "game analysis from:profile")],
                             # Back goes where the user came from:
                             # the stats sheet that opens the profile.
                             [("↩️ Back", "stats")]]
            _profile_session = (
                _STATS_SESSION
                if _stats_edits_in_place(player) else "")
            want = " ".join(parts[1:]).strip().lower()

            def _with_prestige(text: str, key: str) -> str:
                # D-1 (dead-things revival): ladder badge/title on
                # the profile when the player has earned any.
                try:
                    from ...games.reward_ladder import prestige_line
                    pline = prestige_line(engine.db, key)
                except Exception:  # noqa: BLE001 - garnish only
                    pline = ""
                return f"{text}\n{pline}" if pline else text

            if want:
                for prof in engine.store.all():
                    if want in prof.key.lower() or want in prof.name.lower():
                        return _actionable_or_text(
                            _game_text_for_platform(
                                _with_prestige(
                                    render_full_profile(
                                        prof,
                                        title=TitleStore(engine.db).active(
                                            prof.key)),
                                    prof.key),
                                chat_key),
                            _profile_rows,
                            session=_profile_session,
                            session_edit=bool(_profile_session))
                return f"no player found matching {want!r}."
            if player is not None:
                return _actionable_or_text(
                    _game_text_for_platform(
                        _with_prestige(
                            render_full_profile(
                                engine.store.get_for(player),
                                display_name=getattr(player, "name", ""),
                                title=TitleStore(engine.db).active(player.key),
                            ),
                            player.key),
                        chat_key,
                    ),
                    _profile_rows,
                    session=_profile_session,
                    session_edit=bool(_profile_session))
            return "usage: /game profile [name]"
        if verb == "achievements":
            # D-3 (dead-things revival): achievements unlocked and
            # announced, but no surface ever listed them or showed
            # the tracked goals' progress — the progress API had
            # zero callers and its table stayed empty. This verb is
            # that surface: unlocked list + the 16 progress bars.
            from ...games.achievements import (
                get_achievements,
                render_progress,
            )
            want = " ".join(parts[1:]).strip().lower()
            target = None
            if want:
                for prof in engine.store.all():
                    if want in prof.key.lower() \
                            or want in prof.name.lower():
                        target = prof
                        break
                if target is None:
                    return f"no player found matching {want!r}."
            elif player is not None:
                target = engine.store.get_for(player)
            if target is None:
                return "usage: /game achievements [name]"
            unlocked = get_achievements(engine.db, target.key)
            lines = [f"🏆 Achievements — {target.name} "
                     f"({len(unlocked)} unlocked)"]
            if unlocked:
                for ach in unlocked:
                    lines.append(
                        f"  ✅ {ach.get('name', ach.get('id', '?'))}")
            else:
                lines.append("  none yet — win a game to start.")
            lines.append("")
            lines.append(render_progress(
                engine.db, target.key, target.name))
            return _actionable_or_text(
                _game_text_for_platform("\n".join(lines), chat_key),
                [[("👤 Profile", "game profile"),
                  ("📊 My stats", "stats")],
                 [("🏆 Leaderboard", "game leaderboard"),
                  ("🎮 Play", "game list")]])
        if verb == "analysis":
            # the full gameplay record — career totals, per-game
            # record, arena fight patterns from the real finished
            # rooms, recent form, tips. A records surface in the
            # profile/stats flow, never a match-end message. The
            # chart rides with it: an FPS end screen plotted from
            # the same records (see .games.analysis_chart).
            from ...games.analysis import build_analysis
            from ...games.analysis_chart import (
                MEDIA_PLATFORMS,
                render_analysis_chart,
            )
            # the source token rides the opening button ("game
            # analysis from:stats") — the back button returns
            # there. A typed /game analysis carries no source
            # and backs to the profile, the hub. A finished
            # final cannot be re-rendered by a command, so its
            # back goes to the game menu, where play starts.
            _source = ""
            _rest = list(parts[1:])
            if _rest and str(_rest[0]).lower().startswith("from:"):
                _source = str(_rest[0]).split(":", 1)[1].strip().lower()
                _rest = _rest[1:]
            _back_cmd = {"stats": "stats",
                         "final": "game list"}.get(_source, "game profile")
            _analysis_rows = [[("⬅️ Back", _back_cmd)],
                              [("👤 Profile", "game profile"),
                               ("📊 My stats", "stats")]]
            _analysis_session = (
                _STATS_SESSION
                if _stats_edits_in_place(player) else "")

            def _analysis_reply(prof: Any) -> Any:
                text = build_analysis(
                    engine.db, prof.key,
                    display_name=getattr(prof, "name", ""))
                media = None
                session = _analysis_session
                platform = str(
                    getattr(prof, "platform", "") or "").strip().lower()
                if platform in MEDIA_PLATFORMS:
                    # best-effort: any failure renders text-only,
                    # exactly as before — the chart never eats a reply.
                    chart = render_analysis_chart(
                        engine.db, prof.key,
                        display_name=getattr(prof, "name", ""),
                        out_path=_analysis_chart_path(self, prof.key))
                    if chart.get("ok"):
                        media = {
                            "path": str(chart["path"]),
                            "kind": "image",
                            "caption": str(chart.get("headline") or ""),
                        }
                        # a charted render is a fresh photo, never
                        # a text edit of the stats sheet: a text
                        # message cannot become a photo by editing,
                        # so the session edit would swallow the
                        # chart. The back button re-anchors the
                        # session on the profile/stats view.
                        session = ""
                return _actionable_or_text(
                    text, _analysis_rows,
                    session=session,
                    session_edit=bool(session),
                    media=media)

            want = " ".join(_rest).strip().lower()
            if want:
                for prof in engine.store.all():
                    if want in prof.key.lower() or want in prof.name.lower():
                        return _analysis_reply(prof)
                return f"no player found matching {want!r}."
            if player is not None:
                return _analysis_reply(player)
            return "usage: /game analysis [name]"
        if verb == "stats":
            want = " ".join(parts[1:]).strip().lower()
            if want:
                for prof in engine.store.all():
                    if want in prof.key.lower() or want in prof.name.lower():
                        return _actionable_or_text(
                            _game_text_for_platform(
                                self._profile_line(prof), chat_key),
                            [[("🎮 Play", "game list"),
                              ("🏆 Leaderboard", "game leaderboard")]])
                return f"no player found matching {want!r}."
            if player is not None:
                return _actionable_or_text(
                    _game_text_for_platform(
                        self._profile_line(
                            engine.store.get_for(player),
                            display_name=getattr(player, "name", ""),
                        ),
                        chat_key,
                    ),
                    [[("🎮 Play", "game list"),
                      ("🏆 Leaderboard", "game leaderboard")]])
            return "usage: /game stats [name]"
        if verb == "balance":
            if player is None:
                return "balance needs a chat sender — run it where you play."
            prof = engine.store.get_for(player)
            return _actionable_or_text(
                _balance_text(prof, chat_key),
                [[("🎮 Play", "game list")]])
        if verb == "shop":
            rest = " ".join(parts[1:]).strip()
            _shop_session = (
                _SHOP_SESSION if _edits_in_place(player) else "")
            if rest.startswith("buy ") and player is not None:
                # election policy: a live shop_sale in this chat
                # discounts the buy — the receipt names it.
                try:
                    from ...games.tournaments_seasons import policy_multipliers_for_chat
                    _sale = float(policy_multipliers_for_chat(
                        self.context, chat_key).get("shop_sale") or 0.0)
                except Exception:  # noqa: BLE001 - no sale, list price
                    _sale = 0.0
                ok, msg = engine.economy.purchase(
                    player, rest[4:].strip(), sale_pct=_sale)
                return _actionable_or_text(
                    msg,
                    [[("🛒 Shop", "game shop"),
                      ("🎒 Inventory", "inventory")]],
                    session=_shop_session,
                    session_edit=bool(_shop_session))
            text = engine.economy.catalog_text("", player)
            items = [i for i in engine.economy.catalog("")
                     if i.slug not in ("gear_sword", "gear_armor")]
            # One row per pair: a single row carrying every Buy
            # button breaks Telegram's 8-buttons-per-row cap (the
            # catalogue holds ~20 items), so the keyboard fails and
            # the shop ships with no working buttons at all.
            buy_pairs = [(f"🛒 Buy {i.name}", f"game shop buy {i.slug}")
                         for i in items]
            rows = [buy_pairs[i:i + 2]
                    for i in range(0, len(buy_pairs), 2)]
            # The gear header names /inventory — the kit is one tap
            # away, never a command to guess. Back goes where the
            # user came from: the profile hub that opens the shop.
            rows.append([("🎒 Inventory", "inventory")])
            rows.append([("↩️ Back", "game profile")])
            # The shop OPENS the shop live session: kit / back taps
            # edit this one message on Telegram.
            return _actionable_or_text(
                text, rows,
                session=_shop_session,
                session_edit=bool(_shop_session))
        if verb in ("use", "freeze"):
            # Spend a bought consumable where it works: a Fast Pass
            # jumps the matchmaking queue, a Time Freeze pauses your
            # turn clock. The engine refuses before spending when
            # the item can't apply — buying one only banks it.
            if player is None:
                return "use needs a chat sender — run it where you play."
            item = ("time_freeze" if verb == "freeze"
                    else " ".join(parts[1:]).strip().lower())
            if item == "fast_pass":
                ok, msg = engine.use_fast_pass(player)
                rows = [[("⚔️ Queue status", "game queue"),
                         ("🛒 Shop", "game shop")]]
            elif item == "time_freeze":
                ok, msg = engine.use_time_freeze(player, chat_key)
                rows = [[("🎮 Table", "game table"),
                         ("🛒 Shop", "game shop")]]
            elif not item:
                return ("use what? /game use fast_pass jumps the "
                        "matchmaking queue; /game use time_freeze "
                        "pauses your turn clock for one turn.")
            else:
                return (f"nothing to use {item!r} on — usable items: "
                        "fast_pass, time_freeze. /game shop lists them.")
            return _actionable_or_text(msg, rows)
        if verb == "gems":
            # the gem shop: prestige only, earned from achievements,
            # raid wins and tournament championships — never sold.
            if player is None:
                return "gems need a chat sender — run it where you play."
            from ...games.economy import GEM_SHOP, gem_shop_text
            rest = " ".join(parts[1:]).strip()
            if rest.startswith("buy "):
                ok, msg = engine.economy.purchase_gem(
                    player, rest[4:].strip())
                return _actionable_or_text(
                    msg,
                    [[("💎 Gem shop", "game gems"),
                      ("🛒 Coin shop", "game shop")]])
            text = gem_shop_text(engine.db, player.key)
            buy_pairs = [(f"💎 Buy {slug}", f"game gems buy {slug}")
                         for slug, _desc, _cost in GEM_SHOP]
            rows = [buy_pairs[i:i + 2]
                    for i in range(0, len(buy_pairs), 2)]
            rows.append([("🛒 Coin shop", "game shop")])
            rows.append([("↩️ Back", "game profile")])
            return _actionable_or_text(text, rows)
        if verb == "fair":
            # provable-fairness status for the live table in this chat
            from ...games.fairness import FAIR_GAMES, verify
            seed_rows = [[("🔒 My seed", "game seed")]]
            if live is None or live.game not in FAIR_GAMES:
                # no live fair table: the last finished one's reveal
                # is served on demand (it is never blasted at settle).
                reveal = engine.last_fair_reveal(chat_key)
                if reveal:
                    return _actionable_or_text(reveal, seed_rows)
                return _actionable_or_text(
                    ("🔒 provably-fair tables: "
                     + ", ".join(FAIR_GAMES) + "\n"
                     "start one and the house publishes a sha256 "
                     "commitment before the first draw — after the "
                     "game, /game fair shows the seed so you can "
                     "verify every draw.\n"
                     "/game seed <word> — set your own entropy."),
                    seed_rows)
            fair = (live.state or {}).get("fair") or {}
            commit = str(fair.get("commit") or "")
            draws = int(fair.get("draws") or 0)
            revealed = bool(fair.get("revealed"))
            lines = [f"🔒 {live.game} — provably fair",
                     f"   commitment: {commit}",
                     f"   your seed: {fair.get('client', 'house')}",
                     f"   draws so far: {draws}"]
            if revealed:
                seed = str(fair.get("seed") or "")
                ok = verify(commit, seed)
                lines.append(f"   revealed: {seed}")
                lines.append("   sha256(seed) == commitment: "
                             + ("✓ checks out" if ok else "✗ MISMATCH"))
            else:
                lines.append("   seed revealed when the game ends.")
            return _actionable_or_text("\n".join(lines), seed_rows)
        if verb == "seed":
            if player is None:
                return "seed needs a chat sender — run it where you play."
            from ...games.fairness import FAIR_GAMES, set_client_seed
            word = " ".join(parts[1:]).strip()
            if not word:
                return "usage: /game seed <word> — your entropy for fair tables."
            if live is not None and live.game in FAIR_GAMES \
                    and (live.state or {}).get("fair"):
                return ("finish this table first — the commitment already "
                        "binds your current seed.")
            try:
                seed = set_client_seed(engine.db, player.key, word)
            except ValueError as exc:
                return str(exc)
            return _actionable_or_text(
                (f"🎲 your fair seed is now {seed!r} — every future "
                 f"fair table mixes it into the draws."),
                [[("🎮 Play", "game list")]])
        if verb == "events":
            from ...games.seasons import describe_seasons
            return _actionable_or_text(
                describe_seasons(engine.db),
                [[("🎮 Play", "game list")]])
        if verb == "pledges":
            # mayoral pledges become group quests: the hook in the
            # engine finish path records every pledge a mayor made;
            # this lists the open ones, and "pledge done <n>" pays
            # the mayor 🪙50 for delivering one.
            from ...games.deepening import pledge_done, pledges_for

            if len(parts) > 1 and parts[1].lower() == "done":
                if player is None:
                    return "pledge done needs a chat sender — say it where the group plays."
                try:
                    pid = int(parts[2])
                except (IndexError, ValueError):
                    return "usage: /game pledge done <n> — the number from /game pledges."
                row = pledge_done(getattr(self.context, "db", None), pid)
                if not row:
                    return f"no pledge #{pid} — /game pledges lists the open ones."
                if row.get("done"):
                    return f"pledge #{pid} is already done."
                try:
                    engine = self._game_engine()
                    from ...games.players import Player as _P

                    mkey = str(row.get("mayor_key") or "")
                    platform, _, sender = mkey.partition(":")
                    mayor = _P.from_sender(
                        platform or "telegram", sender or mkey,
                        name=str(row.get("mayor_name") or ""))
                    engine.store.add_coins(mayor, 50,
                                           "pledge delivered")
                except Exception:  # noqa: BLE001
                    pass
                return (f"✅ pledge #{pid} done — "
                        f"“{row.get('pledge', '')}” delivered by "
                        f"{row.get('mayor_name', 'the mayor')} "
                        f"(+🪙50 to the mayor).")
            rows = pledges_for(getattr(self.context, "db", None), chat_key)
            if not rows:
                return ("no open mayoral pledges in this group — win a "
                        "political election and pledge, and your promises "
                        "become group quests here.")
            lines = ["🗳️ **open mayoral pledges** — group quests the "
                     "mayor promised:"]
            for row in rows:
                lines.append(f"  {row['id']}. “{row['pledge']}” — "
                             f"{row['mayor_name']}")
            lines.append("mark one delivered with "
                         "`/game pledge done <n>` (+🪙50 to the mayor).")
            return _actionable_or_text(
                "\n".join(lines),
                [[("🗳️ Play political", "game political")]]
                + self._group_games_home_rows())
        if verb == "season":
            # the quarterly group season (AA-16): every finished
            # group game folds its points into this board; at the
            # quarter boundary the season closes and ranks 1-3 are
            # paid through the group economy purse.
            from ...games.tournaments_seasons import current_season
            season, board = current_season(chat_key, context=self.context)
            lines = [f"🏆 **Season {season['id']}** — quarterly group "
                     "season (ranks 1–3 win coins from the group purse "
                     "when the quarter closes)"]
            rows = board.standings()
            if rows:
                for row in rows:
                    lines.append(
                        f"  {row['rank']}. {row['player']} — "
                        f"{row['points']} pts · {row['wins']}W / "
                        f"{row['games']}G")
                # season pass: the caller's points against the pass
                # tiers — reached rewards and the next rung.
                if player is not None:
                    try:
                        from ...games.deepening import season_pass_tiers
                        mine = next((r for r in rows
                                     if r.get("player") == player.name),
                                    None)
                        pts = int(mine["points"]) if mine else 0
                        info = season_pass_tiers(pts)
                        reached = info["reached"]
                        nxt = info["next"]
                        if reached:
                            got = ", ".join(
                                f"{c} {u} @ {t} pts"
                                for t, u, c in reached)
                            lines.append(f"🎫 season pass ({pts} pts) — "
                                         f"reached: {got}.")
                        if nxt is not None:
                            lines.append(
                                f"🎫 next pass tier: {nxt[2]} {nxt[1]} "
                                f"at {nxt[0]} pts "
                                f"({nxt[0] - pts} to go).")
                        else:
                            lines.append("🎫 season pass: every tier "
                                         "reached.")
                    except Exception:  # noqa: BLE001
                        pass
            else:
                lines.append("no results yet — finish any group game "
                             "to open the board.")
            return _actionable_or_text(
                "\n".join(lines), [[("🎮 Play", "game list")]])
        if verb == "quiz":
            return self._control_quiz(parts, chat_key, player=player,
                                      kind=kind, is_owner=is_owner,
                                      is_group_admin=is_group_admin)
        if verb == "tournament":
            return self._control_tournament(parts, chat_key, player=player,
                                            kind=kind)
        if verb == "jam":
            return self._control_jam(parts, chat_key, player=player,
                                     kind=kind)
        if verb == "league":
            return self._control_league(parts, chat_key, player=player,
                                        kind=kind, is_owner=is_owner)
        if verb in ("mystery", "hunt", "election"):
            return self._control_async_game(verb, parts, chat_key,
                                            player=player, kind=kind,
                                            message=message)

        if verb == "queue":
            if player is None:
                return "queue needs a chat sender — run it where you play."
            from ...games.matchmaking import QUEUE_GAMES, match_status
            rest = " ".join(parts[1:]).strip().lower()
            leave_rows = [[("🚪 Leave queue", "game dequeue")]]
            if not rest:
                status = match_status(engine.db, player.key)
                if status:
                    return _actionable_or_text(status, leave_rows)
                return _actionable_or_text(
                    "not queued. /game queue <game> — get matched.\n"
                    "queueable: " + ", ".join(QUEUE_GAMES),
                    [[(f"⚔️ Queue {g}", f"game queue {g}")
                      for g in QUEUE_GAMES]])
            result = engine.matchmaker.enqueue(player, chat_key, rest)
            # Leave queue only when the enqueue actually queued —
            # a refusal (unknown game, already queued) stays plain.
            if match_status(engine.db, player.key):
                return _actionable_or_text(result, leave_rows)
            return result
        if verb in ("dequeue", "unqueue", "leavequeue"):
            if player is None:
                return "dequeue needs a chat sender."
            return engine.matchmaker.dequeue(player.key)
        if verb == "ratings":
            if player is None:
                return "ratings needs a chat sender — run it where you play."
            from ...games.matchmaking import render_ratings
            game = parts[1].lower() if len(parts) > 1 else ""
            text = render_ratings(engine.db, game)
            if game:
                return _actionable_or_text(
                    text, [[(f"🎮 Play {game}", f"game {game}")]])
            return _actionable_or_text(
                text, [[("🎮 Play", "game list")]])
        if verb == "join":
            if player is None:
                return "join needs a chat sender — say it where the game is live."
            text = "\n".join(engine.join(chat_key, player)) or "joined."
            rows = _game_live_move_rows(engine, chat_key, player)
            if rows is None:
                return text
            return _actionable_or_text(text, rows)
        if verb == "invite":
            if player is None:
                return "invite needs a chat sender — say it where the game is live."
            if len(parts) < 2:
                return ("usage: /game invite <game_name> [who]\n"
                        "the code is the invite — your friend accepts with "
                        "/game accept <code> from any chat.")
            game_name = parts[1].lower()
            to_label = parts[2] if len(parts) > 2 else ""
            return self._challenge_player(game_name, to_label, chat_key,
                                          player)
        if verb == "pvp" and len(parts) > 1 and parts[1].lower() not in (
                "easy", "normal", "hard", "expert"):
            # /pvp @user — challenge a specific person DM-to-DM
            if player is None:
                return "pvp needs a chat sender — say it where you play."
            return self._challenge_player("pvp", parts[1], chat_key,
                                          player)
        if verb == "accept":
            if player is None:
                return ("accept needs a chat sender — paste the /game accept "
                        "<code> in the chat where you play.")
            if len(parts) < 2:
                return "usage: /game accept <invite_code>"
            code = parts[1]
            try:
                relay = self._game_relay()
                relay_room = relay.accept_invite(code, chat_key, player)
                # tell the inviter their friend joined (the accepter is
                # already looking at this chat)
                self._relay_send(
                    relay_room.chat_a,
                    f"🎮 {player.name} accepted your "
                    f"{relay_room.game_name} invite — game on! play in "
                    f"your DM, moves are relayed.")
                return _actionable_or_text(
                    (f"🎮 connected! {relay_room.game_name} vs "
                     f"{relay_room.player_a.name} — play here in this "
                     f"chat, your moves are relayed to them.\n"
                     f"/game relay shows the connection status anytime."),
                    [[("🚪 Quit", "game quit")]])
            except ValueError as exc:
                return str(exc)
        if verb == "relay":
            # /game relay — connection status for DM-to-DM multiplayer
            relay = self._game_relay()
            status = relay.status_text(chat_key)
            if status is None:
                return ("no active relay here.\n"
                        "/game invite <game> [who] — challenge someone\n"
                        "/game accept <code> — join their game")
            # heartbeat: a status check proves this side is alive
            code = relay.chat_to_relay.get(chat_key)
            if code:
                relay.touch(code)
            return status
        if verb == "reclaim":
            # /game reclaim — take back a stale table (creator/admin
            # after 15m idle, anyone seated after 30m). A live table
            # refuses honestly, naming who may reclaim it and when.
            if player is None:
                return "reclaim needs a chat sender."
            admin = bool(is_group_admin) or bool(is_owner)
            out = engine.reclaim(chat_key, player, is_admin=admin)
            return "\n".join(out)
        if verb == "nudge":
            # /game nudge — remind a waiting lobby (mafia holding
            # for humans) instead of letting it sit silent.
            nudge = engine.lobby_nudge(chat_key)
            if nudge is None:
                return ("no lobby is waiting here — start one with "
                        "/game mafia (group) and friends join with "
                        "/game join.")
            return "\n".join(nudge)
        if verb == "quests":
            # /game quests [game] — this season's per-game quests
            # (the seasons/quests bridge on top of mastery).
            if player is None:
                return "quests need a chat sender."
            from ...games.game_quests import quest_status_text
            game_name = parts[1].lower() if len(parts) > 1 else ""
            if not game_name:
                live = engine.live(chat_key)
                game_name = live.game if live is not None else "trivia"
            if game_name not in engine.games:
                return (f"unknown game {game_name!r} — try "
                        "/game quests trivia (or rps, hangman).")
            return quest_status_text(
                engine.db, chat_key, game_name,
                getattr(player, "key", ""))
        if verb == "onboarding":
            # /game onboarding [start | done <step>] — the honest
            # onboarding status: boost day + cap state, tutorial
            # progress, earn paths, ledger totals. No arg = status.
            if player is None:
                return "onboarding needs a chat sender — run it where you play."
            from ...games.onboarding import (
                complete_tutorial_step,
                normalize_step_id,
                onboarding_status_text,
                start_boost,
            )
            from ...games.progression import award_xp
            sub = parts[1].lower() if len(parts) > 1 else "status"
            if sub == "start":
                res = start_boost(engine.db, player.key)
                if not res.get("ok"):
                    return (f"couldn't start your boost "
                            f"({res.get('reason', 'unknown')})"
                            + (f" — {res.get('detail', '')}"
                               if res.get("detail") else ""))
                if res.get("already"):
                    return onboarding_status_text(engine.db, player.key)
                return (f"🚀 your 7-day new-player boost is on — "
                        f"XP x2, coins x1.5, uncapped by default, "
                        f"ends {res['boost']['end_date']}.\n"
                        + onboarding_status_text(engine.db, player.key))
            if sub == "done":
                step = normalize_step_id(
                    " ".join(parts[2:]) if len(parts) > 2 else "")
                if step is None:
                    return ("usage: /game onboarding done <step> — e.g. "
                            "/game onboarding done math (or tutorial_math, "
                            "/math). Steps run in order; only the next "
                            "one can complete.")
                def _reward(_key: str, _xp: int, _coins: int,
                            _reason: str) -> None:
                    try:
                        award_xp(engine.store, player, int(_xp),
                                 reason=_reason)
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        engine.store.add_coins(player, int(_coins),
                                               reason=_reason)
                    except Exception:  # noqa: BLE001
                        pass
                res = complete_tutorial_step(
                    engine.db, player.key, step, _reward)
                if not res.get("ok"):
                    if res.get("reason") == "out_of_order":
                        return (f"not yet — complete "
                                f"{res.get('expected')} first "
                                f"(/game onboarding shows the order).")
                    if res.get("reason") == "already_completed":
                        return f"{step} is already done."
                    return (f"couldn't complete {step} "
                            f"({res.get('reason', 'unknown')}).")
                nxt = res.get("next")
                tail = (f"\nnext: {nxt['title']} — {nxt['command']}"
                        if nxt else "\ntutorial complete — every step paid out.")
                return (f"📖 tutorial: {step} done — +{res['xp']} XP, "
                        f"+{res['coins']} 🪙.{tail}")
            if sub != "status":
                return ("usage: /game onboarding [start | done <step>] — "
                        "no arg shows your status.")
            return _actionable_or_text(
                onboarding_status_text(engine.db, player.key),
                [[("👤 Profile", "game profile"),
                  ("🎯 Quests", "game quests")],
                 [("🧠 Daily quiz", "game quiz")]],
                session="")
        if verb in engine.games:
            # Per-game toggle (D5): this one game off in this chat —
            # refused honestly before the table opens. (Whole-feature
            # games-off is gated earlier in handle_control.)
            from ...partner.chat_modes import game_disabled_reply as _game_off_reply
            from ...partner.chat_modes import is_game_disabled as _game_off
            if _game_off(chat_key, verb):
                return _game_off_reply(verb)
            if player is None:
                return "start a game from a chat — I need to know who's at the table."
            # "/hangman daily" — same word for everyone, all day
            # "/game case timed" — countdown mode with a speed bonus
            # "/game connect4 hard" — AI/puzzle difficulty
            # "/game gomoku big" — mastery-gated variant (see game.variants)
            words = [p.lower() for p in parts[1:]]
            daily = "daily" in words
            timed = "timed" in words
            difficulty = next(
                (w for w in words
                 if w in ("easy", "normal", "hard", "expert")),
                "normal")
            game_def = engine.games[verb]
            variant = next(
                (w for w in words
                 if w in getattr(game_def, "variants", {})),
                "")
            # One-command wager starts (owner ask, live 2026-11-04):
            # "/slots 2000" / "/blackjack 500" — a lone positive-
            # integer word in the tail is the stake.  Only the casino
            # wager games read a tail word this way; junk words never
            # parse as an amount, so "/slots abc" plays exactly as
            # "/slots" always has.
            amount = 0
            if verb in ("slots", "blackjack"):
                amount = next(
                    (int(w) for w in words
                     if w.isdigit() and int(w) > 0), 0)
            if verb == "slots" and amount:
                return self._slots_quickstart(
                    engine, chat_key, player, kind=kind, amount=amount)
            try:
                room, msgs = engine.start(chat_key, verb, player, kind=kind,
                                          daily=daily, timed=timed,
                                          difficulty=difficulty,
                                          variant=variant,
                                          bet=amount)
            except ValueError as exc:
                return str(exc)
            if msgs and not msgs[0].startswith("🎮"):
                msgs[0] = f"🎮 {msgs[0]}"  # the table-opening banner
            # flag honesty: a mode word this game doesn't support is
            # said out loud instead of silently dropped — the old
            # "/game ttt daily" just played a normal game and never
            # said so. The one test is engine.game_modes() (named
            # new_state param, or **kw + the supports_* attribute),
            # so chat, brain tool and CLI all agree on what counts.
            from ...games.engine import game_modes as _game_modes
            _modes = _game_modes(game_def)
            _ignored: list[str] = []
            if daily and not _modes["daily"]:
                _ignored.append("daily")
            if timed and not _modes["timed"]:
                _ignored.append("timed")
            if any(w in ("easy", "normal", "hard", "expert")
                   for w in words) and not _modes["difficulty"]:
                _ignored.append("difficulty")
            _known = {"daily", "timed", "easy", "normal", "hard",
                      "expert"} | set(_modes["variants"])
            _ignored.extend(w for w in words if w not in _known
                            and not w.isdigit())
            # show the difficulty mode so it's clear what's active —
            # only the modes the game actually honors.
            _diff_parts: list[str] = []
            if _modes["difficulties"]:
                _diff_parts.append(f"🎯 difficulty: {difficulty}")
            if daily and _modes["daily"]:
                _diff_parts.append("📅 daily")
            if timed and _modes["timed"]:
                _diff_parts.append("⏱️ timed")
            if variant:
                _diff_parts.append(f"🃏 {variant}")
            # mastery tier: shown at every game start
            try:
                from ...games.mastery import get_one_game_stats, mastery_line
                _diff_parts.append(mastery_line(
                    verb, get_one_game_stats(engine.db, player.key, verb)))
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._control_game", e)
            diff_line = " · ".join(_diff_parts)
            body = "\n".join(msgs) or engine.describe(room)
            text = f"{diff_line}\n{body}" if diff_line else body
            if _ignored:
                _names = sorted(set(_ignored))
                _verb = "isn't" if len(_names) == 1 else "aren't"
                text += (f"\n⚠️ {', '.join(_names)} {_verb} a mode "
                         f"for {verb} — played standard. "
                         "(daily lives on /game hangman daily · timed "
                         "on /game case timed · difficulty on games "
                         "with a 🎯 ladder, e.g. /game duel hard.)")
            return _actionable_or_text(
                text, _game_start_rows(body))
        if verb == "delete":
            if player is None:
                return "delete needs a chat sender — run it where you play."
            rest = " ".join(parts[1:]).strip().lower()
            store = engine.store
            if rest == "confirm":
                exp = self._delete_pending.pop(player.key, 0)
                if exp < time.time():
                    from ...social.chat.tgbot_buttons import actionable

                    return actionable(
                        "nothing to confirm (confirmations expire "
                        "after 5 minutes).",
                        [[("🗑️ Start the delete", "game delete")]],
                        session="game", session_edit=True)
                prof = store.get_for(player)
                if store.soft_delete(player.key):
                    return (
                        f"🗑️ {prof.name or 'your'} profile is deleted.\n"
                        f"changed your mind? just play any game within 48 hours "
                        f"and it comes back untouched.\n"
                        f"after 48h it's gone for good and a fresh profile starts.")
                return "nothing to delete — no live profile found."
            if rest == "cancel":
                self._delete_pending.pop(player.key, None)
                return "cancelled — your profile is safe."
            prof = store.get_for(player)
            if not prof.games_played and not prof.coins and not prof.xp:
                return "nothing to delete — you don't have a profile yet."
            self._delete_pending[player.key] = time.time() + 5 * 60
            try:
                from ...games.progression import level_for_xp
                lvl = level_for_xp(prof.xp)
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._control_game:421", e)
                lvl = 1
            from ...social.chat.tgbot_buttons import actionable

            return actionable(
                f"⚠️ delete your game profile?\n"
                f"level {lvl} · 🪙 {prof.coins} · "
                f"{prof.games_played} games · {prof.wins}W-{prof.losses}L\n"
                f"this wipes XP, coins, gear, skills and stats.\n"
                f"you have 48 hours to undo it — just play any game.",
                [[("🗑️ Delete everything", "game delete confirm")],
                 [("✅ Keep everything", "game delete cancel")]],
                session="game", session_edit=True)
        from ...social.chat.tgbot_buttons import actionable

        return actionable(
            f"unknown game {verb!r}.",
            [[("🎮 Game list", "game list")]],
            session="game", session_edit=True)

    def _slots_quickstart(self, engine: Any, chat_key: str,
                          player: Any, *, kind: str,
                          amount: int) -> Any:
        """``/slots <amount>`` — the whole bet-and-spin dance in one
        command (owner ask, live 2026-11-04).

        Drives the exact seams a player drives by hand: open the
        table (``engine.start``), place the wager (the ``bet`` move —
        the game's own purse path escrows it), pull the lever (the
        ``spin`` move — settles from that escrow as always).  A table
        already open is played in place: the caller is seated first
        when a seat is free.

        Refusals stay honest and leave no zombie state: when the
        purse won't cover the stake, a table THIS command opened is
        closed again and only the refusal is posted; a table that was
        already open keeps its exact prior state and is never spun at
        a different amount than the one asked for.

        Presentation (2026-11-06): slots is a live SESSION — the
        settled result declares its actions (Rematch / Fairness /
        Leaderboard as buttons, never text hints) and rides the
        LiveSessionRegistry, so a replay EDITS the session message
        instead of posting a fresh wall per play. The fairness
        note rides this merged reply exactly ONCE: the start
        render's copy leads (the commitment precedes the draw,
        visibly) and the settle render's duplicate is dropped —
        printing both was the twice-told fairness block in the
        owner's screenshot.
        """
        # The turn settles in the same command, so the card must
        # not post beside the session render (see
        # _muted_table_card) — the whole drive runs muted. A
        # minimal runtime without the helper simply never mutes
        # (the old behaviour).
        mute = getattr(self, "_muted_table_card", None)
        with (mute() if callable(mute) else nullcontext()):
            return self._slots_quickstart_turn(
                engine, chat_key, player, kind=kind, amount=amount)

    def _slots_quickstart_turn(self, engine: Any, chat_key: str,
                               player: Any, *, kind: str,
                               amount: int) -> Any:
        """The bet-and-spin drive itself, run muted by
        :meth:`_slots_quickstart`."""
        live = engine.live(chat_key)
        if live is not None and live.game != "slots":
            # another table is live: today's start refusal, verbatim —
            # engine.start raises it before touching any state.
            try:
                engine.start(chat_key, "slots", player, kind=kind)
            except ValueError as exc:
                return str(exc)
            return "slots is live."  # pragma: no cover - start raises
        lines: list[str] = []
        fresh = False
        note = ""
        if live is None:
            room, msgs = engine.start(chat_key, "slots", player,
                                      kind=kind)
            fresh = True
            # The start render is dropped whole — the how-to card
            # is the dance this command exists to skip — except its
            # fairness note, which leads this reply (see docstring).
            note = next((m for m in msgs if m.startswith("🔒")), "")
            if note:
                lines.append(note)
        else:
            room = live
            if room.player(player.key) is None:
                joined = engine.join(chat_key, player)
                if room.player(player.key) is None:
                    return "\n".join(joined)
                lines.extend(joined)
        bet_out = engine.move(chat_key, f"bet {amount}", player,
                              kind=kind)
        if int(room.state.get("escrow", 0)) != amount:
            # the stake did not land at the asked amount (the purse
            # refused it): never spin on a different wager.
            if fresh:
                engine.quit(chat_key)
            return "\n".join(bet_out) or "bet refused."
        lines.extend(bet_out)
        spin_out = engine.move(chat_key, "spin", player, kind=kind)
        if note:
            # The settle render carries the same note (identical
            # hash-free text, riding as one line of the joined
            # settle); in this one merged reply it appears once —
            # the leading copy above.
            deduped: list[str] = []
            for m in spin_out:
                if note in m:
                    parts = m.split("\n")
                    if note in parts:
                        parts.remove(note)
                        m = "\n".join(parts)
                deduped.append(m)
            spin_out = deduped
        lines.extend(spin_out)
        text = "\n".join(lines)
        if engine.live(chat_key) is not None:
            # The spin did not settle the table — a plain mid-table
            # render, no result actions to declare.
            return text
        # Settled: declare the result's actions and the session.
        # The funnel posts the first result and records it under
        # "slots"; a replay (registry hit) edits that message.
        from ...games.fairness import FAIR_GAMES
        from ...social.chat.tgbot_buttons import actionable

        buttons = [[("🔁 Rematch", "game rematch"),
                    ("🏆 Leaderboard", "game leaderboard")]]
        if "slots" in FAIR_GAMES:
            buttons[0].append(("🔒 Fairness", "game fair"))
        frames = list(room.state.get("_spin_frames") or [])
        if frames:
            # Live-edit spin — only when the surface can actually
            # edit the message back: no adapter for this platform
            # (a test double, a send-only surface) means the final
            # text goes out as before, unanimated, so no caller
            # that reads the reply as the result ever sees a
            # "spinning…" frame in place of the settle.
            platform = (chat_key or "").partition(":")[0].strip()
            adapter = (getattr(getattr(self, "gateway", None),
                               "adapters", {}) or {}).get(platform)
            if adapter is not None:
                # The sent message is frame 0 (all reels spinning);
                # the animator edits it in place — one reel landing
                # per second — and lands the settled result with its
                # buttons.  The lead lines (bet + fairness note)
                # ride every frame so the message never loses
                # context mid-spin.
                spin_text = "\n".join(spin_out)
                lead = text[:-len(spin_text)].rstrip("\n") \
                    if spin_text and text.endswith(spin_text) else ""
                join = (lambda f: f"{lead}\n{f}") if lead else (lambda f: f)
                self._animate_slots_spin(
                    chat_key, [join(f) for f in frames[1:]], text, buttons)
                return actionable(
                    join(frames[0]), [], session="slots",
                    session_edit=bool(self._live_session_registry().lookup(
                        chat_key, "slots")))
        return actionable(
            text, buttons, session="slots",
            session_edit=bool(self._live_session_registry().lookup(
                chat_key, "slots")))

    def _animate_slots_spin(self, chat_key: str, frames: list[str],
                            final_text: str, buttons: Any) -> None:
        """Drive one slots spin's live-edit animation in a daemon
        thread.  The funnel posts frame 0 (all reels spinning);
        this waits for that message to be recorded under the
        ``slots`` live session, then edits it in place — one reel
        per second — and lands the settled result with its buttons.

        Edits ride the adapter's queued live-edit verb (1/s per
        message, latest-only) so a slow round-trip never stalls
        the animation; without it the synchronous session edit is
        used.  If a new table opens mid-spin (rematch) the
        animation aborts rather than painting over it, and if
        every edit fails the settled result is sent fresh — the
        player must never be left staring at spinning reels with
        no result.  WhatsApp rides the same verb where the bridge
        supports edits; where it does not, the fresh-send fallback
        is the degradation."""
        import threading
        import time as _time

        from ...social.chat.base import ChatRef

        def _run() -> None:
            try:
                registry = self._live_session_registry()
            except Exception:  # noqa: BLE001 - no session, no animation
                return
            message_id = ""
            for _ in range(100):
                message_id = registry.lookup(chat_key, "slots") or ""
                if message_id:
                    break
                _time.sleep(0.05)
            if not message_id:
                # The sent message was never recorded under the
                # session (funnel quirk, restart): the result still
                # has to reach the player — send it fresh rather
                # than leaving a "spinning…" message with no outcome.
                try:
                    platform = (chat_key or "").partition(":")[0].strip() \
                        or "telegram"
                    self.gateway.send(platform, chat_key, final_text,
                                      buttons=buttons)
                except Exception:  # noqa: BLE001 - nothing left to try
                    pass
                return
            platform = (chat_key or "").partition(":")[0].strip() \
                or "telegram"
            chat_id = (chat_key or "").partition(":")[2].strip()
            chat = ChatRef(platform=platform, chat_id=chat_id)
            adapter = (getattr(self.gateway, "adapters", {}) or {}) \
                .get(platform)

            def _still_settled() -> bool:
                # A new live table means the player rematched:
                # stop painting the old spin over the new table.
                try:
                    return self._game_engine().live(chat_key) is None
                except Exception:  # noqa: BLE001 - engine gone: stop
                    return False

            def _edit(text: str, *, final: bool = False) -> bool:
                try:
                    queue_edit = getattr(adapter, "queue_live_edit",
                                         None) if adapter else None
                    if callable(queue_edit):
                        # final=True must reach the queue (wave 55:
                        # it only chose buttons, so the settled
                        # spin waited the tick interval and a stale
                        # frame could overwrite it).
                        if queue_edit(
                                chat, message_id, text,
                                **({"buttons": buttons, "final": True}
                                   if final else {})):
                            return True
                        # Wave 66: a refused queue (the base
                        # adapter's stub, or a stopped queue)
                        # falls through to the synchronous edit —
                        # returning False here left the spin
                        # unanimated and the settle to a fresh
                        # send on every queue-less surface.
                    from ...social.chat.live_session import edit_session_message
                    return bool(edit_session_message(
                        adapter, chat, message_id, text,
                        buttons=buttons if final else None))
                except Exception:  # noqa: BLE001 - degrade to fallback
                    return False

            try:
                for frame in frames:
                    _time.sleep(1.0)
                    if not _still_settled():
                        return
                    _edit(frame)
                _time.sleep(1.0)
                if not _still_settled():
                    return
                if not _edit(final_text, final=True):
                    raise RuntimeError("final spin edit refused")
            except Exception:  # noqa: BLE001 - the result must land
                try:
                    self.gateway.send(platform, chat_key, final_text,
                                      buttons=buttons)
                except Exception:  # noqa: BLE001 - nothing left to try
                    pass

        threading.Thread(target=_run, name="slots-spin",
                         daemon=True).start()

    def _challenge_player(self, game_name: str, to_label: str,
                          chat_key: str, player: Any) -> str:
        """DM-to-DM challenge: create a relay invite for ``game_name``
        addressed to ``to_label``. Shared by ``/game invite``,
        ``/pvp @user`` and ``/arena challenge``."""
        if player is None:
            return "challenging needs a chat sender — say it where you play."
        try:
            relay = self._game_relay()
            invite = relay.create_invite(
                chat_key, player, game_name, to_label=to_label)
        except ValueError as exc:
            return str(exc)
        share = (f"invite ready for {invite.game_name} — share this:\n"
                 f"/game accept {invite.code}\n"
                 f"(expires in 1 hour, works from any chat)")
        target = self._resolve_invite_target(chat_key, to_label)
        if target is not None:
            sent = self._relay_send(
                target,
                f"🎮 {player.name} invited you to play "
                f"{invite.game_name}!\n"
                f"to accept: /game accept {invite.code}\n"
                f"(expires in 1 hour)")
            if sent:
                return (f"invite sent to {to_label} for "
                        f"{invite.game_name}.\n{share}")
        return share

    # ── arena gear commands ──────────────────────────────────────────────────
    def _control_gear(self, cmd: str, ref: str, *,
                      player: Any = None) -> str:
        """Persistent equipment: /inventory /equip /unequip /repair.

        Gear lives in the game_gear table (never in-memory only): buying
        from /game shop forges a piece with its own durability, wearing
        it down in arena battles, breaking at 0, repairable for coins.
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        engine = self._game_engine()
        store, gear = engine.store, engine.gear
        prof = store.get_for(player)
        ref = (ref or "").strip().lower()
        # The kit rides the shop live session: equip / unequip /
        # repair confirmations edit the shop message in place on
        # Telegram instead of spawning a follow-up per tap.
        _kit_session = (
            _SHOP_SESSION if _edits_in_place(player) else "")

        def _piece_line(inst: Any) -> str:
            from ...games.gear import GEAR_CATALOG, durability_display, effective_stats
            from ...social.chat.design import name as _design_name
            from ...social.chat.design import number as _design_number
            defn = GEAR_CATALOG.get(inst.slug)
            stats = ""
            if defn is not None:
                atk, df = effective_stats(defn)
                stats = (f"+{_design_number(atk)} atk" if defn.slot == "weapon"
                         else f"+{_design_number(df)} def")
                if defn.set_name:
                    stats += f" · {_design_name(defn.set_name)} set"
            broken = " 💥 BROKEN" if inst.broken else ""
            return (f"{_design_name(inst.display_name())} [{inst.slug}] — "
                    f"{stats} · "
                    f"{durability_display(defn, inst.durability, inst.max_durability)}"
                    f"{broken}")

        if cmd == "inventory":
            from ...social.chat.design import divider as _design_divider
            from ...social.chat.design import name as _design_name
            from ...social.chat.design import number as _design_number
            from ...social.chat.design import section as _design_section
            lines = [f"🎒 {_design_name(player.name)}'s kit — "
                     f"🪙 {_design_number(prof.coins)}"]
            worn = gear.equipped(player.key)
            if worn:
                lines.append(_design_section("EQUIPPED"))
                for slot in ("weapon", "armor", "trinket"):
                    inst = worn.get(slot)
                    if inst:
                        lines.append(f"  [{slot}] {_piece_line(inst)}")
            pieces = [i for i in gear.list(player.key) if not i.equipped]
            if pieces:
                if worn:
                    lines.append(_design_divider())
                lines.append(_design_section("CLOSET"))
                for inst in pieces:
                    lines.append(f"  {_piece_line(inst)}")
            if not worn and not pieces:
                lines.append("no gear yet — /game shop has swords & armor.")
            from ...games.gear import detect_set_bonus
            bonus = detect_set_bonus(worn)
            if bonus:
                lines.append(
                    f"✨ {_design_name(bonus.set_name)} set complete — "
                    f"{_design_name(bonus.combo_name)}! "
                    f"(+{_design_number(int(bonus.atk_pct * 100))}% atk, "
                    f"+{_design_number(int(bonus.def_pct * 100))}% def, "
                    f"combo every {_design_number(bonus.combo_every)} "
                    f"attacks)")
            consumables = ", ".join(
                f"{k}×{v}" for k, v in prof.items.items()) or "none"
            lines.append(f"consumables: {consumables}")
            # The kit's own actions: Equip what sits in the closet,
            # Unequip what's worn, Repair what's broken — and the
            # shop when the kit is empty.
            pairs: list[tuple[str, str]] = []
            for slot in ("weapon", "armor", "trinket"):
                inst = worn.get(slot)
                if inst:
                    if inst.broken:
                        pairs.append((f"🔧 Repair {inst.display_name()}",
                                      f"repair {inst.slug}"))
                    pairs.append((f"📦 Unequip {inst.display_name()}",
                                  f"unequip {inst.slug}"))
            for inst in pieces:
                if inst.broken:
                    pairs.append((f"🔧 Repair {inst.display_name()}",
                                  f"repair {inst.slug}"))
                else:
                    pairs.append((f"⚔️ Equip {inst.display_name()}",
                                  f"equip {inst.slug}"))
            if not worn and not pieces:
                pairs.append(("🛒 Shop", "game shop"))
            # Back goes where the user came from: the shop shelf
            # that opens the kit.
            pairs.append(("↩️ Back", "game shop"))
            rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
            # The kit is a continuation of the shop live session:
            # its taps edit the shop message in place on Telegram.
            return _actionable_or_text(
                "\n".join(lines), rows,
                session=_kit_session,
                session_edit=bool(_kit_session))

        if cmd == "equip":
            if not ref:
                return "equip what? /inventory lists your gear."
            ok, msg = gear.equip(player.key, ref)
            return _actionable_or_text(
                msg, [[("🎒 Inventory", "inventory")]],
                session=_kit_session,
                session_edit=bool(_kit_session))

        if cmd == "unequip":
            ok, msg = gear.unequip(player.key, ref)
            return _actionable_or_text(
                msg, [[("🎒 Inventory", "inventory")]],
                session=_kit_session,
                session_edit=bool(_kit_session))

        if cmd == "repair":
            if not ref:
                return "repair what? /inventory lists your gear."
            ok, msg = gear.repair(player.key, ref)
            if not ok:
                return _actionable_or_text(
                    msg, [[("🎒 Inventory", "inventory")]],
                    session=_kit_session,
                    session_edit=bool(_kit_session))
            # msg is "DisplayName|cost" — deduct coins atomically, then apply.
            # spend_coins re-checks the balance inside its lock, so a stale
            # prof.coins read can't let two concurrent repairs overspend.
            try:
                name, cost_s = msg.rsplit("|", 1)
                cost = int(cost_s)
            except ValueError:
                return msg
            inst = gear.find(player.key, ref)
            if inst is None:
                return "lost track of that piece — try again."
            # re-verify the piece still needs repair (durability may have
            # changed since the cost was computed)
            if inst.durability >= inst.max_durability:
                return _actionable_or_text(
                    f"{inst.display_name()} is already at full.",
                    [[("🎒 Inventory", "inventory")]],
                    session=_kit_session,
                    session_edit=bool(_kit_session))
            new_balance = store.spend_coins(player, cost,
                                            f"repair:{inst.slug}")
            if new_balance is None:
                prof_now = store.get_for(player)
                return _actionable_or_text(
                    (f"repairing {name} costs 🪙 {cost} — "
                     f"you have 🪙 {prof_now.coins}."),
                    [[("🎒 Inventory", "inventory")]],
                    session=_kit_session,
                    session_edit=bool(_kit_session))
            if gear.apply_repair(inst.id):
                return _actionable_or_text(
                    f"🔧 {name} — good as new, 🪙 {cost}.",
                    [[("🎒 Inventory", "inventory")]],
                    session=_kit_session,
                    session_edit=bool(_kit_session))
            # repair failed after taking coins — refund, never lose coins.
            # (False also means a concurrent repair already fixed it.)
            store.add_coins(player, cost, f"repair-refund:{inst.slug}")
            return _actionable_or_text(
                f"repair didn't go through — 🪙 {cost} refunded.",
                [[("🎒 Inventory", "inventory")]],
                session=_kit_session,
                session_edit=bool(_kit_session))

        return f"unknown gear command {cmd!r}."

    # ── progression ──────────────────────────────────────────────────────────
    def _control_level(self, *, player: Any = None) -> str:
        """Show persistent progression: level, XP bar, stat growth."""
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.progression import (
            ARENA_LOSS_XP,
            ARENA_WIN_XP,
            GAME_LOSS_XP,
            GAME_WIN_XP,
            level_stat_bonus,
            xp_bar,
            xp_for_level,
            xp_progress,
        )
        engine = self._game_engine()
        prof = engine.store.get_for(player)
        level, into, span = xp_progress(prof.xp)
        bonus = level_stat_bonus(level)
        nxt = xp_for_level(level + 1)
        lines = [
            f"⭐ {player.name} — level {level} ({prof.xp} XP)",
            f"   {xp_bar(prof.xp)}",
            f"   {nxt - prof.xp} XP to level {level + 1}",
        ]
        if level > 1:
            bits = [f"+{bonus['max_hp']} max HP", f"+{bonus['atk']} atk"]
            if bonus["def"]:
                bits.append(f"+{bonus['def']} def")
            lines.append(f"   arena stats: {', '.join(bits)}")
        else:
            lines.append("   arena stats: base (level up to grow)")
        try:
            from ...games.stats import StatStore
            rpg = StatStore(engine.db).get(player.key)
            pref = StatStore(engine.db).get_levelup_pref(player.key)
            lines.append(
                f"   attributes: strength {rpg.strength} · stamina "
                f"{rpg.stamina} · mana {rpg.mana} · intelligence "
                f"{rpg.intelligence}")
            if rpg.unspent:
                lines.append(
                    f"   📊 {rpg.unspent} unspent attribute point(s) — "
                    f"spend with /stats <attr> · level-up mode: "
                    f"{pref['mode']} ({pref['alloc']}) — "
                    f"change with /stats mode <auto|manual|prompt> [alloc]")
            else:
                lines.append(
                    f"   level-up mode: {pref['mode']} "
                    f"({pref['alloc']}) — change with /stats mode "
                    f"<auto|manual|prompt> [alloc]")
        except Exception as e:
            record_failure("runtime_games.RuntimeGamesMixin._control_level", e)
        lines.append(
            f"   earn: arena win +{ARENA_WIN_XP} / loss +{ARENA_LOSS_XP}, "
            f"other games win +{GAME_WIN_XP} / loss +{GAME_LOSS_XP}")
        if prof.games_played:
            lines.append(
                f"   {prof.games_played} games played · "
                f"{prof.wins} wins · best streak {prof.best_streak}")
        return _actionable_or_text(
            "\n".join(lines),
            [[("🎮 Play", "game list"),
              ("📊 My stats", "game stats")]])

    def _control_skills(self, tail: str, *, chat_key: str = "",
                        player: Any = None) -> str:
        """Learnable battle skills: /skill | /skill learn <name> |
        /skill upgrade <name> | /skill combos.

        Skills persist in ``game_skills`` — learned once, yours forever.
        Active skills are cast in the arena with ``skill <name>``;
        passives apply automatically every battle.  Learning costs
        coins and may require a player level.  The exciting actives
        can be upgraded through tiers (II, III) — stronger hits,
        shorter cooldowns, new effects.
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.progression import level_for_xp
        from ...games.skills import (
            SKILL_CATALOG,
            SkillStore,
            effective_def,
            max_tier,
            resolve_skill,
            tier_name,
        )

        # One rung of the message design system: names in script,
        # key numbers in double-struck digits. Slugs and commands
        # stay plain ASCII — they are typed back, and a styled
        # command is an untypable command.
        from ...social.chat.design import (
            bold as _design_bold,
        )
        from ...social.chat.design import (
            divider as _design_divider,
        )
        from ...social.chat.design import (
            header as _design_header,
        )
        from ...social.chat.design import (
            name as _design_name,
        )
        from ...social.chat.design import (
            number as _design_number,
        )
        from ...social.chat.design import (
            section as _design_section,
        )
        engine = self._game_engine()
        store = engine.store
        skills = SkillStore(engine.db)
        prof = store.get_for(player)
        level = level_for_xp(prof.xp)
        learned = skills.learned(player.key)
        tiers = skills.tiers(player.key)
        # career usage from finished arena rooms — filled in by
        # the list view, the only surface that shows it (a fresh
        # player, or a fight before tracking, reads empty).
        skill_used: dict[str, int] = {}
        combo_used: dict[str, int] = {}
        tail = (tail or "").strip()

        def _skill_line(defn: Any) -> str:
            kind = "⚔️" if defn.kind == "active" else "🛡️"
            cd = f", {defn.cooldown}-turn cd" if defn.cooldown else ""
            extra = ""
            if defn.mult:
                extra = f" · {defn.hits}×{defn.mult:g}× dmg"
            if defn.heal_pct:
                extra = f" · heals {int(defn.heal_pct * 100)}% HP"
            if defn.dodge:
                extra = " · dodges next attack"
            if defn.counter_mult:
                extra += f" · {defn.counter_mult:g}× counter"
            if defn.atk_buff:
                extra = f" · +{defn.atk_buff} atk {defn.buff_turns}t"
            if defn.def_bonus:
                extra = f" · +{defn.def_bonus} def"
            if defn.atk_bonus:
                extra = f" · +{defn.atk_bonus} atk"
            if defn.hp_bonus:
                extra = f" · +{defn.hp_bonus} max HP"
            if defn.crit_bonus:
                extra = f" · +{int(defn.crit_bonus * 100)}% crit"
            if defn.ignore_def_pct:
                extra = (f" · ignores {int(defn.ignore_def_pct * 100)}% "
                         f"def")
            up = " ⬆️" if max_tier(defn) > 1 else ""
            lock = "" if level >= defn.level_req else " 🔒"
            return (f"{kind} {_design_name(defn.name)} [{defn.slug}]{up}{lock}\n"
                    f"   {defn.school} · {defn.desc}\n"
                    f"   lvl {_design_number(defn.level_req)}+ · "
                    f"🪙 {_design_number(defn.cost)}{cd}{extra}")

        def _learned_line(slug: str) -> str:
            defn = SKILL_CATALOG.get(slug)
            if not defn:
                return ""
            tier = tiers.get(slug, 1)
            eff = effective_def(defn, tier)
            tag = "active" if defn.kind == "active" else "passive"
            nxt = ""
            if tier < max_tier(defn):
                up = defn.tiers[tier - 1]
                nxt_name = tier_name(defn, tier + 1)
                nxt = (f" → ⬆️ {_design_name(nxt_name)} "
                       f"(🪙 {_design_number(up.cost)}, "
                       f"lvl {_design_number(up.level_req)}+)")
            # usage: how it casts, and how often it has — the cast
            # line is the skill's own numbers (mana, cooldown,
            # once-per-battle); the count is the career record
            # from finished rooms, empty before tracking.
            use = ""
            if defn.kind == "active":
                bits = [f"{_design_number(eff.mana_cost)} mana"]
                if eff.cooldown:
                    bits.append(f"{_design_number(eff.cooldown)}-turn cd")
                if eff.once_per_battle:
                    bits.append("once per battle")
                use = "\n     cast: " + " · ".join(bits)
                used = skill_used.get(slug, 0)
                if used:
                    use += f" · cast {_design_number(used)}× in fights"
            else:
                use = "\n     always on in the arena"
            return f"  ✅ {_design_name(eff.name)} ({tag}){nxt}{use}"

        if not tail or tail.lower() in ("list", "show"):
            lines = [f"🥋 {_design_name(player.name)}'s skills — level "
                     f"{_design_number(level)}, "
                     f"🪙 {_design_number(prof.coins)}"]
            if learned:
                # career usage fills the learned lines with their
                # cast line and fight counts (empty before tracking
                # — usage is a bonus, never a blocker).
                try:
                    from ...games.analysis import collect_usage
                    skill_used, combo_used, _n_tracked = collect_usage(
                        engine.db, player.key)
                except Exception:  # noqa: BLE001
                    skill_used, combo_used = {}, {}
                lines.append(_design_section("LEARNED"))
                for slug in learned:
                    line = _learned_line(slug)
                    if line:
                        lines.append(line)
                # the pairs this player can actually cast: both
                # halves learned. Every combo's recipe lives in
                # /skill combos; this is the player's own book.
                from ...games.skills import COMBO_CATALOG
                mine = [(k, c) for k, c in sorted(
                    COMBO_CATALOG.items(), key=lambda kv: kv[1].name)
                    if k[0] in learned and k[1] in learned]
                if mine:
                    lines.append(_design_divider())
                    lines.append(_design_section("YOUR COMBOS"))
                    for (first, second), combo in mine:
                        used = combo_used.get(combo.name, 0)
                        used_txt = (f" · hit {_design_number(used)}×"
                                    if used else "")
                        lines.append(
                            f"  ⚡ {_design_name(combo.name)}\n"
                            f"     {first} → {second} — "
                            f"{combo.desc}{used_txt}")
                    lines.append("cast one in a live fight with "
                                 "combo first + second.")
                lines.append("cast actives in the arena with "
                             "skill name; upgrade with "
                             "/skill upgrade name.")
            else:
                lines.append("no skills learned yet.")
            # The school catalogue lives BEHIND a tap, never in this
            # view: the skills display shows only what the player
            # has learnt. /skill school opens the catalogue.
            # The list's own actions: Browse the school, Upgrade
            # what's learned and has a next tier (a tap that can't
            # pay, or a level short, fails honestly — the same rule
            # the learn reply ships), and Cast the player's own
            # combos when a fight is live in this chat (shared rule
            # with the combos catalog — see _live_combo_pairs).
            pairs: list[tuple[str, str]] = []
            for slug in learned:
                defn = SKILL_CATALOG.get(slug)
                if defn is None:
                    continue
                tier = tiers.get(slug, 1)
                if tier < max_tier(defn):
                    nxt = defn.tiers[tier - 1]
                    pairs.append(
                        (f"⬆️ Upgrade {defn.name} (🪙 {nxt.cost})",
                         f"skill upgrade {defn.slug}"))
            pairs.extend(_live_combo_pairs(engine, chat_key, learned))
            pairs.append(("📚 Browse the school", "skill school"))
            # The list names the arena ("cast actives in the arena")
            # — a stranger reaches it by tapping, never by guessing
            # the command.
            pairs.append(("⚔️ Arena", "game arena"))
            rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
            # The list OPENS the skills live session: Browse / Back
            # taps from here edit this one message on Telegram.
            # session_edit rides too: a Back tap whose tap stamp
            # is lost must still find the recorded message (the
            # school/combos views already declare it — the list
            # did not, so Back could only spawn).
            _list_session = (
                _SKILLS_SESSION if _edits_in_place(player) else "")
            return _actionable_or_text(
                "\n".join(lines), rows,
                session=_list_session,
                session_edit=bool(_list_session))

        parts = tail.split(None, 1)
        verb = parts[0].lower()
        if verb == "school":
            # The school catalogue: every teachable skill, as its
            # own view — reached from the skills list's Browse
            # button, never printed into the learnt-only view.
            lines = [f"📚 {_design_header('THE SCHOOL')} — "
                     f"{_design_name(player.name)} · "
                     f"🪙 {_design_number(prof.coins)}"]
            avail = [d for s, d in SKILL_CATALOG.items()
                     if s not in learned]
            if avail:
                lines.append(_design_section("TEACHES"))
                for defn in avail:
                    lines.append("  " + _skill_line(defn).replace(
                        "\n", "\n  "))
                lines.append("learn one: /skill learn name")
            else:
                lines.append("you've learned everything the school "
                             "teaches.")
            pairs: list[tuple[str, str]] = []
            for defn in avail:
                pairs.append((f"📚 Learn {defn.name}",
                              f"skill learn {defn.slug}"))
            # Back goes where the user came from: the learnt-only
            # list that opened the school.
            pairs.append(("↩️ Back", "skill"))
            rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
            # A continuation of the skills live session: the tap
            # edits the list message in place on Telegram.
            _school_session = (
                _SKILLS_SESSION if _edits_in_place(player) else "")
            return _actionable_or_text(
                "\n".join(lines), rows,
                session=_school_session,
                session_edit=bool(_school_session))
        if verb == "combos":
            from ...games.skills import COMBO_CATALOG
            if not COMBO_CATALOG:
                return "no dual-cast combos exist yet."
            lines = [f"⚡ {_design_header('DUAL-CAST COMBOS')} — "
                     "setup first, payoff second:"]
            for (first, second), combo in sorted(
                    COMBO_CATALOG.items(), key=lambda kv: kv[1].name):
                costs = (f"{_design_number(int(combo.hp_cost_pct * 100))}% HP, "
                         f"{_design_number(combo.mana_cost)} mana, "
                         f"+{_design_number(combo.extra_cd)} cd")
                lines.append(
                    f"  🔥 {_design_name(combo.name)}\n"
                    f"     {first} → {second}\n"
                    f"     {combo.desc}\n"
                    f"     costs: {costs}")
            lines.append("cast with: combo first + second")
            text = "\n".join(lines)
            # Cast rides the live fight in THIS chat — the shared
            # rule with the skill list's "your combos" section
            # (see _live_combo_pairs). The Arena button is the
            # discovery half: a stranger with no live fight starts
            # one by tapping, never by guessing the command.
            pairs = _live_combo_pairs(engine, chat_key, learned)
            pairs.append(("⚔️ Arena", "game arena"))
            # Back goes where the user came from: the learnt-only
            # list that names the combos.
            pairs.append(("↩️ Back", "skill"))
            rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
            _combos_session = (
                _SKILLS_SESSION if _edits_in_place(player) else "")
            return _actionable_or_text(
                text, rows,
                session=_combos_session,
                session_edit=bool(_combos_session))
        if verb not in ("learn", "upgrade") or len(parts) < 2:
            return ("usage: /skill  ·  /skill learn name  ·  "
                    "/skill upgrade name  ·  /skill combos  ·  "
                    "/skill school")
        defn = resolve_skill(parts[1])
        if defn is None:
            return (f"no such skill {parts[1]!r} — /skill school lists "
                    f"the school.")
        if verb == "learn":
            if defn.slug in learned:
                return f"you already know {_design_name(defn.name)}."
            if level < defn.level_req:
                return (f"{_design_name(defn.name)} needs level "
                        f"{_design_number(defn.level_req)} — "
                        f"you're level {_design_number(level)}.")
            if prof.coins < defn.cost:
                return (f"{_design_name(defn.name)} costs "
                        f"🪙 {_design_number(defn.cost)} — "
                        f"you have 🪙 {_design_number(prof.coins)}.")
            new_balance = store.spend_coins(player, defn.cost,
                                            f"skill:{defn.slug}")
            if new_balance is None:
                return "couldn't take the coins — try again."
            if not skills.learn(player.key, defn.slug):
                # charged but not recorded — refund, never lose coins
                store.add_coins(player, defn.cost,
                                f"skill-refund:{defn.slug}")
                return "learning failed — coins refunded."
            # the legacy recognizes its heir
            title_note = ""
            title_id = ""
            title_name = ""
            if defn.slug == "slaying_force":
                try:
                    from ...games.titles import TITLE_CATALOG, TitleStore
                    if TitleStore(engine.db).unlock(player.key,
                                                    "cutyps_heir"):
                        title_id = "cutyps_heir"
                        title_name = next(
                            (t.name for t in TITLE_CATALOG
                             if t.id == title_id),
                            "Cutyp's Heir")
                        title_note = (f" 👑 title unlocked: "
                                      f"{_design_bold(title_name)}!")
                except Exception as e:
                    record_failure("runtime_games.RuntimeGamesMixin._control_skills", e)
            up = (" ⬆️ upgradeable — /skill upgrade later"
                  if max_tier(defn) > 1 else "")
            use = ("cast it in the arena with "
                   f"skill {defn.slug}." if defn.kind == "active"
                   else "it's passive — always on in the arena.")
            text = (f"🥋 learned {_design_name(defn.name)}! "
                    f"({defn.school} school){up} — "
                    f"🪙 {_design_number(new_balance)} left. {use}{title_note}")
            # The learned message carries its OWN next-actions — the
            # buttons the message itself names — never the generic
            # Rematch / Next / Leaderboard strip: a learn is not a
            # fight, so "Rematch skill" means nothing here. Upgrade
            # shows the next tier's cost on the button and fails
            # honestly at the tap when the purse is short; Cast
            # starts an arena fight with the skill ready to cast;
            # the title button equips the title this learn just
            # unlocked; My skills lists what the player knows.
            # Buttons are (label, callback) pairs, every callback
            # a real routable command — never a dead button.
            rows: list[list[tuple[str, str]]] = []
            first: list[tuple[str, str]] = []
            if max_tier(defn) > 1:
                nxt = defn.tiers[0]
                first.append((f"⬆️ Upgrade {defn.name} (🪙 {nxt.cost})",
                              f"skill upgrade {defn.slug}"))
            if defn.kind == "active":
                first.append(("⚔️ Cast in Arena", "game arena"))
            if first:
                rows.append(first)
            second: list[tuple[str, str]] = []
            if title_id:
                second.append((f"👑 {title_name}",
                               f"title set {title_id}"))
            second.append(("🥋 My skills", "skill"))
            rows.append(second)
            try:
                from ...social.chat.tgbot_buttons import actionable
                # The learn is a continuation of the skills live
                # session: the confirmation edits the list/school
                # message in place on Telegram.
                _learn_session = (
                    _SKILLS_SESSION if _edits_in_place(player) else "")
                return actionable(text, rows, session=_learn_session,
                                  session_edit=bool(_learn_session))
            except ValueError:
                # A callback over the budget must never eat the
                # reply — the text lands, keyboardless.
                return text
        # ── upgrade ──
        if defn.slug not in learned:
            return (f"you haven't learned {_design_name(defn.name)} yet — "
                    f"/skill learn {defn.slug} first.")
        cur = tiers.get(defn.slug, 1)
        top = max_tier(defn)
        if cur >= top:
            return f"{_design_name(defn.name)} is already at max tier."
        up = defn.tiers[cur - 1]
        nxt_name = tier_name(defn, cur + 1)
        if level < up.level_req:
            return (f"{_design_name(nxt_name)} needs level "
                    f"{_design_number(up.level_req)} — "
                    f"you're level {_design_number(level)}.")
        if prof.coins < up.cost:
            return (f"{_design_name(nxt_name)} costs "
                    f"🪙 {_design_number(up.cost)} to forge — "
                    f"you have 🪙 {_design_number(prof.coins)}.")
        new_balance = store.spend_coins(player, up.cost,
                                        f"skill-up:{defn.slug}:{cur + 1}")
        if new_balance is None:
            return "couldn't take the coins — try again."
        if not skills.upgrade(player.key, defn.slug):
            store.add_coins(player, up.cost,
                            f"skill-up-refund:{defn.slug}")
            return "the upgrade failed — coins refunded."
        more = (" — maxed out! 🏆" if cur + 1 >= top
                else " — more power waits at the next tier.")
        text = (f"⬆️ {_design_name(defn.name)} → "
                f"{_design_name(nxt_name)}! {up.desc} "
                f"(🪙 {_design_number(new_balance)} left){more}")
        # The upgrade's own next steps: cast the stronger skill
        # in the arena, forge the next tier while it waits, and
        # the skill list.
        rows: list = []
        first: list[tuple[str, str]] = []
        if defn.kind == "active":
            first.append(("⚔️ Cast in Arena", "game arena"))
        if cur + 1 < top:
            nxt2 = defn.tiers[cur]
            first.append(
                (f"⬆️ Upgrade {tier_name(defn, cur + 2)} (🪙 {nxt2.cost})",
                 f"skill upgrade {defn.slug}"))
        if first:
            rows.append(first)
        rows.append([("🥋 My skills", "skill")])
        return _actionable_or_text(text, rows)

    def _control_titles(self, tail: str, *, player: Any = None) -> str:
        """Earnable titles: /title | /title set <name> | /title view <name>.

        Titles unlock through arena achievements and milestones.  The
        active title is worn next to your name in the arena.  An
        effect line appears only where the title is equipped — the
        list, unlock messages and locked rows never advertise an
        effect as if it were already on; ``/title view <name>``
        previews what a title does before you wear it.
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.titles import TITLE_CATALOG, TitleStore, title_effect_line
        from ...social.chat.design import bold as _bold
        from ...social.chat.design import digits as _digits
        from ...social.chat.design import divider as _divider
        from ...social.chat.design import header as _header
        from ...social.chat.design import name as _dname
        from ...social.chat.design import section as _section
        engine = self._game_engine()
        store = TitleStore(engine.db)
        # refresh unlocks — achievements earned since last check
        new = store.check_unlocks(player.key)
        tail = (tail or "").strip()
        lines: list[str] = []
        for name in new:
            # the unlock line only: the effect stays off until the
            # title is equipped, so it never reads as already on.
            lines.append(f"👑 new title unlocked: {_bold(name)}!")
        if tail.lower() == "mine":
            # MY TITLES — the earned-only view (owner 2026-12-03):
            # unlocked titles only, each with its real effect line
            # inline — the equipped one live ("⚔️ active: ..."),
            # the rest "⚔️ when equipped: ..." — buffs and debuffs
            # both. Locked titles never appear here; the full
            # catalogue (locked + unlocked) stays /title, untouched.
            # Reached from the "👑 My titles" button and by typing
            # /title mine.
            from ...games.titles import title_block
            cmap = {t.id: t for t in TITLE_CATALOG}
            unlocked = store.unlocked(player.key)
            active = store.active(player.key)
            if active:
                lines.append(title_block(active, player.name))
                _fx = title_effect_line(active, live=True)
                if _fx:
                    lines.append(_fx)
            lines.append(f"👑 {_header('MY TITLES')} — {_dname(player.name)}")
            lines.append(_divider())
            for tid in unlocked:
                t = cmap.get(tid)
                if not t:
                    continue
                mark = " ⭐ active" if t.name == active else ""
                lines.append(f"  ✅ {_bold(t.name)}{mark}")
                lines.append(f"     {_digits(t.desc)}")
                fx_line = title_effect_line(
                    t.name, live=(t.name == active))
                if fx_line:
                    lines.append(f"     {fx_line}")
            lines.append(_divider())
            lines.append("wear one: /title set <name>")
            pairs = [(f"👑 {t.name}", f"title set {t.id}")
                     for tid in unlocked
                     if (t := cmap.get(tid)) is not None
                     and t.name != active]
            pairs.append(("👑 All titles", "title"))
            rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
            return _actionable_or_text("\n".join(lines), rows)
        if not tail or tail.lower() in ("list", "show"):
            cmap = {t.id: t for t in TITLE_CATALOG}
            unlocked = store.unlocked(player.key)
            active = store.active(player.key)
            # the list opens with the centered block for the active
            # title — BOLD on its own line, the name under it — and
            # the live line for what the worn title does. The other
            # rows carry no effect line at all: an unequipped
            # title's effect is never advertised as if it were on
            # — /title view <name> is where you preview one.
            if active:
                from ...games.titles import title_block
                lines.append(title_block(active, player.name))
                _fx = title_effect_line(active, live=True)
                if _fx:
                    lines.append(_fx)
            lines.append(f"👑 {_header('TITLES')} — {_dname(player.name)}")
            lines.append(_divider())
            lines.append(_section("UNLOCKED"))
            for tid in unlocked:
                t = cmap.get(tid)
                if not t:
                    continue
                mark = " ⭐ active" if t.name == active else ""
                lines.append(f"  ✅ {_bold(t.name)}{mark}")
                lines.append(f"     {_digits(t.desc)}")
            locked = [t for t in TITLE_CATALOG if t.id not in unlocked]
            if locked:
                lines.append(_divider())
                lines.append(_section("STILL TO EARN"))
                for t in locked:
                    lines.append(f"  🔒 {_bold(t.name)}")
                    lines.append(f"     {_digits(t.desc)}")
            lines.append(_divider())
            lines.append("wear one: /title set <name> · "
                         "preview one: /title view <name>")
            pairs = [(f"👑 {t.name}", f"title set {t.id}")
                     for tid in unlocked
                     if (t := cmap.get(tid)) is not None
                     and t.name != active]
            rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
            return _actionable_or_text("\n".join(lines), rows)
        parts = tail.split(None, 1)
        verb = parts[0].lower()
        if verb not in ("set", "wear", "use", "view") or len(parts) < 2:
            return ("usage: /title  ·  /title set <name>  ·  "
                    "/title view <name>")
        want = parts[1].strip().lower()
        cmap = {t.id: t for t in TITLE_CATALOG}
        match = None
        for t in TITLE_CATALOG:
            if want == t.id or want == t.name.lower() \
                    or want in t.name.lower():
                match = t
                break
        if match is None:
            return f"no such title {parts[1]!r} — /title lists them."
        if verb == "view":
            # the preview: the centered block + the effect in
            # preview wording + a plain line saying it is NOT
            # equipped yet. Viewing a locked title is allowed —
            # preview only; equipping still needs it unlocked.
            from ...games.titles import title_block
            block = title_block(match.name, player.name)
            is_active = store.active(player.key) == match.name
            is_unlocked = match.id in store.unlocked(player.key)
            if is_active:
                fx_line = title_effect_line(match.name, live=True)
                note = ("you fight as this now — its effects apply "
                        "in every fight.")
                rows = [[("👑 My titles", "title mine")]]
            else:
                fx_line = title_effect_line(match.name)
                if is_unlocked:
                    note = ("not equipped yet — equipping turns "
                            "this on.")
                    rows = [[(f"⚔️ Equip {match.name}",
                              f"title set {match.id}"),
                             ("👑 My titles", "title mine")]]
                else:
                    note = ("not equipped yet — earn it first, then "
                            "equipping turns this on.")
                    rows = [[("👑 My titles", "title mine")]]
            return _actionable_or_text(
                f"{block}\n" + (f"{fx_line}\n" if fx_line else "") + note,
                rows)
        if not store.set_active(player.key, match.id):
            return (f"{match.name} isn't unlocked yet — {match.desc}")
        # the equip reply opens with the centered block — the title
        # BOLD on its own line, the name directly under it — and
        # the sentence names the title bold, never as one plain
        # string next to the name. The effect rides with it, live —
        # the moment you equip is the moment you learn what it does.
        from ...games.titles import title_block, title_effect_line
        from ...social.chat.design import bold as _bold
        block = title_block(match.name, player.name)
        fx_line = title_effect_line(match.name, live=True)
        return _actionable_or_text(
            f"{block}\n" + (f"{fx_line}\n" if fx_line else "") +
            f"👑 you now fight as {_bold(match.name)} — "
            f"its effects apply in every fight.",
            [[("👑 My titles", "title mine")]])

    def _control_stats(self, tail: str, *, player: Any = None) -> str:
        """RPG attributes: /stats | /stats <attr> [points].

        Each level grants attribute points — spend them on strength
        (attack), stamina (HP/defense), mana (skill fuel), or
        intelligence (skill power + combo luck).
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.stats import STAT_NAMES, StatStore, describe_stats, gear_stat_bonuses
        from ...social.chat.design import name as _design_name
        engine = self._game_engine()
        store = StatStore(engine.db)
        # Display-only: points are granted at the actual level-up event
        # in the game engine, never here. This just shows the current
        # state.
        stats = store.get(player.key)
        tail = (tail or "").strip().lower()
        if tail == "mode" or tail.startswith("mode "):
            from ...games.stats import LEVELUP_ALLOCS, LEVELUP_MODES
            parts = tail.split()
            if len(parts) == 1:
                pref = store.get_levelup_pref(player.key)
                return (
                    f"📊 level-up mode: {pref['mode']} "
                    f"({pref['alloc']})\n"
                    f"   modes: auto (spend at level-up) · manual "
                    f"(spend by hand) · prompt (ask at level-up)\n"
                    f"   auto allocations: "
                    f"{', '.join(LEVELUP_ALLOCS)}\n"
                    f"   change: /stats mode "
                    f"<auto|manual|prompt> [alloc]")
            mode = parts[1] if len(parts) > 1 else ""
            alloc = parts[2] if len(parts) > 2 else None
            if mode not in LEVELUP_MODES:
                return (
                    f"unknown level-up mode {mode!r} — use one of "
                    f"{', '.join(LEVELUP_MODES)}")
            if alloc is not None and alloc not in LEVELUP_ALLOCS:
                return (
                    f"unknown allocation {alloc!r} — use one of "
                    f"{', '.join(LEVELUP_ALLOCS)}")
            pref = store.set_levelup_pref(
                player.key, mode=mode, alloc=alloc)
            return (
                f"📊 level-up mode set to {pref['mode']} "
                f"({pref['alloc']}) — unspent points: {stats.unspent}")
        lines: list[str] = []
        if not tail or tail in ("show", "list"):
            gear_bonus = {n: 0 for n in STAT_NAMES}
            try:
                from ...games.gear import GearStore
                gs = GearStore(engine.db)
                loadout = gs.loadout(player.key)
                gear_bonus = gear_stat_bonuses(loadout)
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._control_stats", e)
            lines.append(f"📊 {_design_name(player.name)}'s attributes")
            lines.append(describe_stats(stats, gear_bonus))
            lines.append("spend: /stats <strength|stamina|mana|intelligence> "
                         "[points]")
            # The opening render of the stats live session: on
            # Telegram it posts the flow's ONE message (later
            # renders edit it); elsewhere today's plain reply.
            # session_edit rides too, like the spend renders
            # below: a Back tap from the profile whose tap
            # stamp is lost must still find the recorded
            # message instead of spawning a second sheet.
            return _actionable_or_text(
                "\n".join(lines), _stats_rows(stats.unspent),
                session=_STATS_SESSION
                if _stats_edits_in_place(player) else "",
                session_edit=_stats_edits_in_place(player))
        parts = tail.split()
        attr = parts[0]
        pts = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
        ok, msg = store.spend(player.key, attr, pts, stats=stats)
        if not ok:
            # A failed tap edits the same message with the honest
            # reason — still no new message (Telegram). Elsewhere
            # the bare reason, exactly as today (no buttons added
            # to a surface that never had them here).
            if not _stats_edits_in_place(player):
                return msg
            fresh = store.get(player.key)
            return _actionable_or_text(
                msg, _stats_rows(fresh.unspent),
                session=_STATS_SESSION, session_edit=True)
        fresh = store.get(player.key)
        # A spend is a continuation render of the stats session:
        # on Telegram it EDITS the live message (the tapped sheet,
        # or the recorded one for a typed spend) — one message
        # for the whole flow, numbers updating per tap.
        return _actionable_or_text(
            "📊 " + msg, _stats_rows(fresh.unspent),
            session=_STATS_SESSION
            if _stats_edits_in_place(player) else "",
            session_edit=_stats_edits_in_place(player))

    def _control_gift(self, tail: str, *, player: Any = None) -> str:
        """Player-to-player gifting: /gift @name <coins|gear|item>.

        Two-step with confirmation so nobody fat-fingers their myth
        katana away:

            /gift @ada 100            → preview a gift of 🪙 100
            /gift @ada katana_rare    → preview a gear transfer
            /gift @ada potion         → preview a shop-item gift
            /gift confirm             → execute the pending gift
            /gift cancel              → drop it
            /gift history             → recent gifts sent/received
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.gifting import GiftStore, resolve_recipient
        from ...games.players import Player
        engine = self._game_engine()
        store = GiftStore(engine.db)

        tail = (tail or "").strip()
        low = tail.lower()

        if low in ("", "help"):
            pending = store.pending_for(player.key)
            lines = [
                "🎁 gifting — send coins, gear, or items to another player:",
                "  /gift @name 100          — gift 🪙 100",
                "  /gift @name katana_rare  — gift a gear piece you own",
                "  /gift @name potion       — gift a shop item you own",
                "  /gift confirm | /gift cancel",
                "  /gift history            — recent gifts",
            ]
            if pending is not None:
                lines.append(
                    f"\n⏳ pending: {pending.describe()} — "
                    f"/gift confirm or /gift cancel")
            text = "\n".join(lines)
            if pending is not None:
                return _actionable_or_text(
                    text, [[("✅ Confirm", "gift confirm"),
                            ("❌ Cancel", "gift cancel")]])
            return _actionable_or_text(
                text, [[("📜 History", "gift history")]])

        if low == "history":
            hist = store.history(player.key)
            if not hist:
                return "no gifts yet — be the first to give. /gift @name 100"
            lines = ["🎁 recent gifts:"]
            for g in hist[:10]:
                arrow = "→" if g.giver_key == player.key else "←"
                who = (g.recipient_name if g.giver_key == player.key
                       else g.giver_name)
                lines.append(f"  {arrow} {g.describe()} ({who})")
            return "\n".join(lines)

        if low == "cancel":
            dropped = store.cancel(player.key)
            if dropped is None:
                return "nothing pending — /gift @name 100 to start one."
            if dropped.status != "cancelled":
                # The cancel write failed: the gift is still live.
                # Never claim "nothing moved" over a pending gift.
                return (f"couldn't cancel {dropped.describe()} — the "
                        f"record write failed, so the gift is still "
                        f"pending. /gift confirm would still send it; "
                        f"otherwise it expires in 5 minutes.")
            return _actionable_or_text(
                f"cancelled: {dropped.describe()}. nothing moved.",
                [[("📜 History", "gift history")]])

        if low == "confirm":
            gift = store.pending_for(player.key)
            if gift is None:
                return ("nothing pending (gifts expire after 5 minutes) — "
                        "/gift @name 100 to start one.")
            return _actionable_or_text(
                self._execute_gift(engine, store, gift, player),
                [[("📜 History", "gift history")]])

        # /gift @name <what>
        parts = tail.split(None, 2)
        if len(parts) < 2 or not parts[0].startswith("@"):
            return ("usage: /gift @name <coins|gear|item>\n"
                    "  /gift @ada 100 · /gift @ada katana_rare · "
                    "/gift @ada potion")
        target_label, what = parts[0], parts[1].strip()
        _tlow = target_label.lstrip("@").lower()
        _me_names = {(player.name or "").lower(),
                     getattr(player, "username", "").lower()}
        if _tlow and _tlow in _me_names:
            return "gifting yourself? bold. (no — pick someone else.)"

        prof, err = resolve_recipient(engine.store, target_label)
        if prof is None:
            return err
        if prof.key == player.key:
            return "that's you — pick someone else."
        recipient = Player(key=prof.key, platform=prof.platform or "local",
                           name=prof.name or target_label.lstrip("@"),
                           username=getattr(prof, "username", "") or "")

        # coins: a bare number
        if what.replace(",", "").isdigit():
            amount = int(what.replace(",", ""))
            if amount <= 0:
                return "gift a positive amount of coins."
            if amount > 1_000_000:
                return "that's a lot — keep gifts under 🪙 1,000,000."
            bal = engine.store.get_for(player).coins
            if bal < amount:
                return (f"you have 🪙 {bal} — not enough for 🪙 {amount}. "
                        f"win games to earn more.")
            gift = store.create(player.key, player.name, recipient.key,
                                recipient.name, "coins", str(amount),
                                amount=amount)
            return _actionable_or_text(
                (f"🎁 preview: send 🪙 {amount} to {recipient.name}?\n"
                 f"you'll have 🪙 {bal - amount} left.\n"
                 f"/gift confirm to send · /gift cancel to drop "
                 f"(expires in 5 min)"),
                [[("✅ Confirm", "gift confirm"),
                  ("❌ Cancel", "gift cancel")]])

        slug = what.lower()
        # gear?
        from ...games.gear import GEAR_CATALOG
        if slug in GEAR_CATALOG:
            from ...games.gear import GearStore
            gs = GearStore(engine.db)
            inst = gs.find(player.key, slug)
            if inst is None:
                return (f"you don't own {slug!r} — /inventory to see "
                        f"your gear.")
            gift = store.create(player.key, player.name, recipient.key,
                                recipient.name, "gear", inst.slug)
            return _actionable_or_text(
                (f"🎁 preview: send {inst.display_name()} "
                 f"({inst.slug}) to {recipient.name}?\n"
                 f"it will be unequipped and leave your inventory.\n"
                 f"/gift confirm to send · /gift cancel to drop "
                 f"(expires in 5 min)"),
                [[("✅ Confirm", "gift confirm"),
                  ("❌ Cancel", "gift cancel")]])

        # shop item?
        count = engine.economy.count(player, slug)
        if count > 0:
            gift = store.create(player.key, player.name, recipient.key,
                                recipient.name, "item", slug)
            item = engine.economy._items.get(slug)
            label = item.name if item else slug
            return _actionable_or_text(
                (f"🎁 preview: send {label} ×1 to {recipient.name}?\n"
                 f"you'll have {count - 1} left.\n"
                 f"/gift confirm to send · /gift cancel to drop "
                 f"(expires in 5 min)"),
                [[("✅ Confirm", "gift confirm"),
                  ("❌ Cancel", "gift cancel")]])

        return (f"can't gift {what!r} — not coins, not gear you own, not "
                f"an item you own. /inventory and /game balance to check.")

    def _execute_gift(self, engine: Any, store: Any, gift: Any,
                      player: Any) -> str:
        """Run a confirmed gift. Atomic where the stores allow it; the
        giver is refunded on any mid-transfer failure."""
        from ...games.players import Player
        recipient = Player(key=gift.recipient_key,
                           platform=(gift.recipient_key.partition(":")[0]
                                     or "local"),
                           name=gift.recipient_name)
        giver = Player(key=player.key, platform=player.platform,
                       name=player.name)

        def _done_note(ok: bool) -> str:
            # mark_done's write failed AFTER the transfer landed: the
            # row stays 'pending', so an uninformed re-confirm would
            # send the gift twice. Say so on the success reply.
            if ok:
                return ""
            return ("\n⚠️ the gift went through, but the gift record "
                    "failed to save — do NOT /gift confirm again (it "
                    "would send twice). The leftover pending record "
                    "expires in 5 minutes.")

        if gift.kind == "coins":
            new_bal = engine.store.spend_coins(
                giver, gift.amount, f"gift:out:{gift.id}")
            if new_bal is None:
                store.cancel(player.key)
                return ("couldn't send — your balance changed. gift "
                        "cancelled.")
            try:
                engine.store.add_coins(
                    recipient, gift.amount,
                    f"gift:in:{gift.id}:{giver.name}")
            except Exception as exc:  # noqa: BLE001
                engine.store.add_coins(
                    giver, gift.amount, f"gift:refund:{gift.id}")
                store.cancel(player.key)
                return f"transfer failed ({exc}) — refunded."
            noted = _done_note(store.mark_done(gift.id))
            self._notify_gift(recipient, gift, player)
            return (f"🎁 sent 🪙 {gift.amount} to {gift.recipient_name}! "
                    f"({new_bal} left){noted}")

        if gift.kind == "gear":
            from ...games.gear import GearStore
            gs = GearStore(engine.db)
            inst = gs.find(player.key, gift.ref)
            if inst is None:
                store.cancel(player.key)
                return ("that gear is gone (sold? broken?) — gift "
                        "cancelled.")
            ok, name = gs.transfer(inst.id, recipient.key)
            if not ok:
                store.cancel(player.key)
                return f"transfer failed: {name} — gift cancelled."
            noted = _done_note(store.mark_done(gift.id))
            self._notify_gift(recipient, gift, player)
            return (f"🎁 sent {name} to {gift.recipient_name}! "
                    f"it's in their inventory now.{noted}")

        # item
        if not engine.store.consume_item(giver, gift.ref):
            store.cancel(player.key)
            return "that item is gone — gift cancelled."
        try:
            engine.store.grant_item(recipient, gift.ref)
        except Exception as exc:  # noqa: BLE001
            engine.store.grant_item(giver, gift.ref)  # refund
            store.cancel(player.key)
            return f"transfer failed ({exc}) — refunded."
        noted = _done_note(store.mark_done(gift.id))
        self._notify_gift(recipient, gift, player)
        item = engine.economy._items.get(gift.ref)
        label = item.name if item else gift.ref
        return f"🎁 sent {label} to {gift.recipient_name}!{noted}"

    def _notify_gift(self, recipient: Any, gift: Any, giver: Any) -> None:
        """Best-effort DM to the recipient: 'you got a gift!'.

        Recipient chat key == player key for DMs (platform:sender).
        Never raises — a missed ping must not break the gift.
        """
        try:
            chat_key = gift.recipient_key
            if gift.kind == "coins":
                what = f"🪙 {gift.amount}"
            elif gift.kind == "gear":
                what = gift.ref
            else:
                what = gift.ref
            self._relay_send(
                chat_key,
                f"🎁 {giver.name} sent you a gift: {what}!\n"
                f"check /game balance or /inventory.")
        except Exception as e:
            record_failure("runtime_games.RuntimeGamesMixin._notify_gift", e)

    def _control_daily(self, *, player: Any = None) -> str:
        """The daily hunt: /daily shows today's double-XP status."""
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.daily import daily_hunt_done, daily_hunt_status
        engine = self._game_engine()
        text = daily_hunt_status(engine.db, player.key)
        if daily_hunt_done(engine.db, player.key):
            return text
        return _actionable_or_text(
            text,
            [[("⚔️ Play today's hunt", "game arena"),
              ("📊 My stats", "game stats")]])

    def _control_mastery(self, tail: str, *, player: Any = None) -> str:
        """Per-game mastery tiers: /mastery | /mastery <game>.

        Every non-arena game tracks a mastery rank (Novice → Legend,
        with game-specific names like sudoku's Solver → Grandmaster)
        from cumulative wins, games played, and best score.  Tiers gate
        unlockables — harder sudoku boards, bigger gomoku boards, the
        2048 marathon, long hangman words, trivia sudden death.
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if player is None:
            return "no player here — run this from the chat where you play."
        from ...games.mastery import describe_game_mastery, describe_mastery
        engine = self._game_engine()
        want = (tail or "").strip().lower()
        if want:
            game = engine.games.get(want)
            if game is None:
                return (f"no game {want!r} — /mastery alone lists your "
                        f"tiers.")
            _detail_session = (
                _MASTERY_SESSION if _edits_in_place(player) else "")
            return _actionable_or_text(
                describe_game_mastery(engine.db, player.key, game.name),
                [[(f"🎮 Play {game.name}", f"game {game.name}"),
                  ("↩️ Back", "mastery")]],
                session=_detail_session,
                session_edit=bool(_detail_session))
        from ...games.mastery import board_games
        shown = board_games(engine.db, player.key)[:12]
        pairs: list[tuple[str, str]] = [
            (f"🏅 {game}", f"mastery {game}")
            for _pts, game, _prog, _row in shown]
        pairs.append(("🎮 Play", "game list"))
        rows = [pairs[i:i + 2] for i in range(0, len(pairs), 2)]
        # The board OPENS the mastery live session: a detail tap
        # edits this one message on Telegram. session_edit rides
        # too, like the detail view below: a Back tap whose tap
        # stamp is lost must still find the recorded message
        # instead of spawning a second board.
        _board_session = (
            _MASTERY_SESSION if _edits_in_place(player) else "")
        return _actionable_or_text(
            describe_mastery(engine.db, player.key, player.name),
            rows,
            session=_board_session,
            session_edit=bool(_board_session))

    def _is_relay_move(self, relay_room: Any, text: str) -> bool:
        """Does this message belong to the relayed game?

        Slash engine commands (/pass /status /help …) always go
        through. Plain text only goes through when the relay's game
        recognizes it as a move attempt — casual chat falls through
        to the normal conversation flow instead of triggering
        "waiting on X" spam.
        """
        t = (text or "").strip()
        if not t:
            return False
        if t.startswith("/"):
            from ...games.games.base import parse_command
            cmd, _rest = parse_command(t)
            # /game is the control plane; anything else slash-prefixed
            # is an engine command worth forwarding (the engine itself
            # ignores what it doesn't understand)
            return cmd not in ("", "game")
        try:
            engine = self._game_engine()
            game = engine.games.get(relay_room.game_name)
            if game is not None:
                return bool(game.is_move_text(t))
        except Exception as e:
            record_failure("runtime_games.RuntimeGamesMixin._is_relay_move", e)
        return True

    def _is_game_input(self, chat_key: str, text: str, *,
                       player: Any = None, kind: str = "") -> bool:
        """Would the router treat this message as a seated player's
        input to the game live in this chat?

        The side-effect-free twin of :meth:`_route_game_move`'s
        ownership decision.  The group surface asks it BEFORE the
        defense pipeline runs (the surface turn precedes game
        routing), so a solicited game input is never counted as
        spam by the Moderator's flood/repeat stages — playing
        slots REQUIRES repeated short inputs ("bet 20000",
        "spin", "spin"), and striking a player for them is the
        moderation self-strike defect this probe exists to kill.

        Mirrors the router, with one deliberate narrowing: the
        router AUTO-SEATS a group member the moment they speak
        into a live room, but the exemption requires the sender
        already seated — a non-seated member's text still counts
        as ordinary chat until they are actually at the table.
        Beyond that the verdict is the router's own: games
        feature on, no channel posts, no §33-frozen rooms; a
        relay room defers to :meth:`_is_relay_move`; a live room
        takes the engine's slash commands (never /game, the
        control plane) and any plain text the room's game
        recognises as a move (``is_move_text``).  No seats are
        taken, no moves are made, no state moves — and a probe
        failure answers False: an exemption must be earned, never
        assumed.
        """
        try:
            from ..features import feature_enabled

            if not text or player is None:
                return False
            if not feature_enabled(self.context, "games"):
                return False
            if str(kind).lower() == ChatKind.CHANNEL:
                return False
            if str(kind).lower() == ChatKind.GROUP \
                    and self._group_system_blocked(chat_key):
                return False
            relay = self._game_relay()
            relay_room = relay.get_relay_for_chat(chat_key)
            if relay_room is not None:
                return self._is_relay_move(relay_room, text)
            engine = self._game_engine()
            room = engine.live(chat_key)
            if room is None:
                return False
            if room.player(player.key) is None:
                return False
            if text.startswith("/"):
                from ...games.games.base import parse_command

                cmd, _rest = parse_command(text)
                return cmd not in ("", "game")
            game = engine.games.get(room.game)
            if game is None:
                return False
            return bool(game.is_move_text(text))
        except Exception:  # noqa: BLE001 - a probe failure never exempts
            _log.exception("game input probe failed")
            return False

    def _route_game_move(self, chat_key: str, text: str, *,
                         player: Any = None, kind: str = "dm") -> str | None:
        """While a game is live in this chat, plain messages are game moves.

        The multi-player engine owns every game (42 and counting, every
        platform). Relay rooms (DM-to-DM multiplayer) are checked first.
        """
        try:
            from ..features import feature_enabled

            if not text:
                return None
            if not feature_enabled(self.context, "games"):
                return None
            # Channels don't identify individual senders, so channel
            # posts can never be player moves. (Game commands in
            # channels get a friendly redirect in runtime.py instead.)
            if str(kind).lower() == ChatKind.CHANNEL:
                return None
            if str(kind).lower() == ChatKind.GROUP \
                    and self._group_system_blocked(chat_key):
                # §33: a lapsed/unclaimed room's game freezes —
                # the message is just chat here.
                return None

            # Check for relay room first (DM-to-DM multiplayer)
            relay = self._game_relay()
            relay_room = relay.get_relay_for_chat(chat_key)
            if relay_room is not None and player is not None:
                # Only game moves and engine commands go through the
                # relay. Casual chat ("say that again?") falls through
                # to normal conversation — otherwise every message
                # while it's not your turn spams "waiting on X".
                if not self._is_relay_move(relay_room, text):
                    return None
                # route through the virtual room; the reply goes back to
                # this chat via the normal path, the opponent gets theirs
                # on their own platform
                msgs = relay.relay_move(chat_key, text, player)
                if not msgs:
                    return None
                reply = "\n".join(msgs)
                self._relay_send(relay_room.other_chat(chat_key), reply)
                return reply

            engine = self._game_engine()
            room = engine.live(chat_key)
            if room is not None:
                # Per-game toggle (D5): if this game's toggle was
                # flipped while the table was open (the /chatmode
                # handler ends it, but a crash between toggle and end
                # must never let a move through), refuse the move
                # honestly instead of playing a disabled game.
                from ...partner.chat_modes import game_disabled_reply as _game_off_reply
                from ...partner.chat_modes import is_game_disabled as _game_off
                if _game_off(chat_key, str(getattr(room, "game", "") or "")):
                    return _game_off_reply(str(getattr(room, "game", "") or ""))
                # A live room owns plain messages (moves) and the engine's
                # own commands (/status /pass /shop /leave …).  /game is the
                # control plane, and any OTHER slash command (/mood, /status
                # the bot, …) falls through to the normal control/brain flow.
                if text.startswith("/"):
                    from ...games.games.base import parse_command

                    cmd, _rest = parse_command(text)
                    if cmd in ("", "game"):
                        return None  # not an engine command — let it pass
                    is_engine_command = True
                else:
                    is_engine_command = False
                if player is None:
                    # A live room OWNS this message — it must never silently
                    # fall through to the general brain. In a DM the chat key
                    # is a stable one-human identity, so resolve a
                    # best-effort player from it. In groups/channels we cannot
                    # tell humans apart without a sender id, so say so
                    # honestly instead of dropping the move.
                    if str(kind).lower() == ChatKind.DM:
                        player = self._game_player_for_key(chat_key)
                    else:
                        return ("i couldn't tell who you are in this chat, "
                                "so your move didn't register — the table is "
                                "still open. Try again, or /game quit to "
                                "walk away.")
                msgs: list[str] = []
                # a group auto-seats a new human the moment they SPEAK —
                # engine commands don't seat, they just work
                if (room.kind == "group" and room.player(player.key) is None
                        and not is_engine_command):
                    msgs.extend(engine.join(chat_key, player))
                # Delivery-based dedupe: a typed move whose reply never
                # reached the chat (a send failure) is re-typed by the
                # player — return the stored reply instead of playing
                # the turn twice. Text moves carry no tap identity, so
                # delivery status is the only reliable distinguisher.
                # A legit next-turn identical move after a DELIVERED
                # reply plays normally. Engine commands never dedupe
                # (a repeated /status wants a fresh answer).
                if not is_engine_command:
                    folded = self._game_fold_move(text)
                    last = self._game_last_move(chat_key)
                    if (last is not None
                            and last.get("delivered") is False
                            and last.get("sender") == player.key
                            and last.get("text") == folded
                            and last.get("room") == getattr(room, "id", None)):
                        # The replayed reply is in flight again — its
                        # delivery note must land on this record, so
                        # it goes pending (delivered None) now.
                        self._game_store_last_move(
                            chat_key, sender=last["sender"],
                            text=last["text"],
                            reply=last.get("reply") or "",
                            room=last.get("room"))
                        return last.get("reply")
                # A live room OWNS this message. If the engine crashes on
                # it, the player gets an honest error — the message must
                # NEVER silently fall through to the general brain, or a
                # game move ("fury") gets answered as a chat question.
                try:
                    msgs.extend(engine.move(chat_key, text, player, kind=kind))
                except Exception as exc:  # noqa: BLE001
                    _log.exception("game move crashed for live room %s",
                                   chat_key)
                    detail = f"{type(exc).__name__}: {exc}".strip()
                    return (f"that move broke something on my end "
                            f"({detail or 'unknown error'}) — the table is "
                            f"still open, try again or /game quit to walk "
                            f"away.")
                if not is_engine_command:
                    self._game_store_last_move(
                        chat_key, sender=player.key, text=folded,
                        reply="\n".join(msgs) or "",
                        room=getattr(room, "id", None))
                return "\n".join(msgs) or None
            return None
        except Exception:  # noqa: BLE001 - a game bug must never eat the chat
            _log.exception("game move failed")
            return None

    # ── Game action menu ──────────────────────────────────────────────────
    def _game_move_reply_keyboard(self, chat: Any,
                                  reply: str | None = None) -> Any:
        """``reply_keyboard`` for a game-move reply in this chat.

        Telegram only (the owner asked for tap-to-play on Telegram;
        WhatsApp keeps typed commands — the gateway would forward
        the keyboard to WhatsApp too, since it supports buttons,
        so the gate lives here, not in the adapter). Relay duels
        keep typed moves: their room is virtual, not an engine
        room, so there is no turn to read. A games-disabled chat
        gets nothing — the refusal carries no menu.

        The menu itself (``_game_action_menu``) when a combat game
        is live on a human turn; the hide verb (``[]``) when the
        room closed on this move — the router only answers when a
        room was live, so a missing room now means the game just
        ended; None otherwise (leave the keyboard alone).

        The finish is the exception to the hide: when the caller
        passes the move's reply and that reply derives an inline
        strip (the finish card — Rematch / Equip / Profile /
        Analysis), the strip owns the message, so this returns
        None and the hide is DEFERRED — recorded in
        :meth:`_game_pending_menu_hides` and landed by
        :meth:`_game_consume_pending_hide` on the next control
        reply that carries no buttons. A hide verb riding the
        finish would strip its inline buttons: on Telegram one
        message carries one keyboard. A caller that passes no
        reply keeps the old behaviour — hide the menu on a closed
        room, show it on a live one.
        """
        platform = str(getattr(chat, "platform", "") or "")
        if platform not in _TELEGRAM_EDIT_PLATFORMS:
            return None
        chat_key = str(getattr(chat, "key", "") or "")
        try:
            if self._game_relay().get_relay_for_chat(chat_key) is not None:
                return None
        except Exception:  # noqa: BLE001 - relay lookup never eats a reply
            return None
        try:
            from ...partner.chat_modes import is_games_disabled
            if is_games_disabled(chat_key):
                return None
        except Exception:  # noqa: BLE001 - the mode check never eats a reply
            return None
        engine = self._game_engine()
        menu = _game_action_menu(engine, chat_key)
        if menu is not None:
            # A fresh menu supersedes a stale deferred hide.
            self._game_pending_menu_hides().discard(chat_key)
            self._game_menu_showing().add(chat_key)
            return menu
        try:
            if engine.live(chat_key) is None:
                if reply is not None and _game_text_derives_buttons(reply):
                    self._game_pending_menu_hides().add(chat_key)
                    return None
                self._game_menu_showing().discard(chat_key)
                return []
        except Exception:  # noqa: BLE001 - a dead lookup leaves the keyboard
            return None
        return None

    def _game_menu_showing(self) -> set:
        """Chat keys where a game action menu is on screen.

        Set whenever a move/command reply sends the menu, cleared
        whenever a hide lands — the record that lets a LATER
        non-battle reply clear a stale keyboard (a battle that
        ended without a deferred hide, or a live battle's menu
        under a different message, leaves no pending flag, so the
        pending set alone cannot name it). Lazy on the mixin
        instance, like :meth:`_game_pending_menu_hides`."""
        store = self.__dict__.get("_game_menu_showing_set")
        if not isinstance(store, set):
            store = self.__dict__["_game_menu_showing_set"] = set()
        return store

    def _game_clear_stale_menu(self, message: Any,
                               reply_keyboard: Any, buttons: Any,
                               text: str) -> Any:
        """Clear a stale game action menu before a non-battle reply.

        A battle's persistent keyboard belongs to its turns; under
        any other reply it is stale chrome (owner order 2026-12-07:
        the keyboard follows the message or it clears — the /game
        list over a dead battle's attack/fury/defend grid). The
        next battle move re-shows the menu
        (:meth:`_game_move_reply_keyboard` returns it while a combat
        game is live), so clearing here strands nothing.

        Returns the reply_keyboard this reply should carry: ``[]``
        when the reply can carry the hide itself (buttonless and
        short — one message carries one reply_markup, so a buttoned
        reply can never carry the remove), the caller's keyboard
        otherwise. When the reply cannot carry it, the hide rides a
        short carrier sent FIRST (the menu-grid precedent:
        :meth:`PartnerRuntime._clear_menu_grid_once`) — the
        deferred-hide consumer alone cannot land it, because it
        waits for a buttonless reply and the long path bypasses it
        entirely. Nothing owed → the reply passes through untouched.
        Never raises.
        """
        if reply_keyboard is not None:
            return reply_keyboard
        try:
            chat = getattr(message, "chat", None)
            chat_key = str(getattr(chat, "key", "") or "")
            platform = str(getattr(chat, "platform", "") or "")
            if platform not in _TELEGRAM_EDIT_PLATFORMS:
                return reply_keyboard
            showing = self._game_menu_showing()
            pending = self._game_pending_menu_hides()
            if chat_key not in showing and chat_key not in pending:
                return reply_keyboard
            if (not buttons
                    and not _game_text_derives_buttons(text)
                    and len(text) <= _game_clear_text_cap(platform)):
                pending.discard(chat_key)
                showing.discard(chat_key)
                return []
            result = self.gateway.send(
                platform, chat,
                "⌨️ battle keys cleared — this message carries its "
                "own buttons.",
                reply_keyboard=[])
            if result is not None and getattr(result, "ok", False):
                pending.discard(chat_key)
                showing.discard(chat_key)
        except Exception as exc:  # noqa: BLE001 - a stale keyboard
            record_failure(                # never eats a reply
                'runtime.PartnerRuntime._game_clear_stale_menu', exc)
        return reply_keyboard

    def _game_pending_menu_hides(self) -> set:
        """Chat keys whose deferred action-menu hide is still owed.

        A finish message defers its hide (its inline strip owns
        the message); the hide lands on the next control reply in
        that chat that carries no buttons. The set is lazy on the
        mixin instance — a bare mixin in a probe has none until
        a finish defers one.
        """
        store = self.__dict__.get("_game_menu_hide_pending")
        if not isinstance(store, set):
            store = self.__dict__["_game_menu_hide_pending"] = set()
        return store

    def _game_consume_pending_hide(self, message: Any,
                                   reply_keyboard: Any, buttons: Any,
                                   text: str) -> Any:
        """Resolve a deferred menu hide for this control reply.

        Returns ``[]`` (and clears the flag) only when a hide is
        pending for this chat AND this reply carries no keyboard
        of its own — no caller keyboard, no authored buttons, and
        no derivable strip. Any other reply leaves the flag
        alone: the hide waits for the next buttonless reply. A
        reply whose text derives buttons never consumes it —
        attaching ``[]`` there would strip the strip, the same
        bug one message later. Non-Telegram chats never owe a
        hide (the menu gate is Telegram-only).
        """
        if reply_keyboard is not None or buttons:
            return reply_keyboard
        chat = getattr(message, "chat", None)
        chat_key = str(getattr(chat, "key", "") or "")
        pending = self._game_pending_menu_hides()
        if chat_key not in pending:
            return reply_keyboard
        if str(getattr(chat, "platform", "") or ""
               ) not in _TELEGRAM_EDIT_PLATFORMS:
            return reply_keyboard
        if _game_text_derives_buttons(text):
            return reply_keyboard
        pending.discard(chat_key)
        return []

    def _game_command_reply_keyboard(
            self, message: Any, reply: Any, command: Any) -> Any:
        """``reply_keyboard`` for a game-command reply.

        Same Telegram-only gate as :meth:`_game_move_reply_keyboard`.
        Only plain-string replies carry a keyboard: a reply with
        authored inline buttons keeps them — a message carries one
        keyboard, and on the Bot API adapter the reply keyboard
        would strip the buttons (the start reply's Quit, the quit
        reply's Play / My stats). So a buttoned reply leaves the
        keyboard alone, and the menu arrives on the next move reply
        instead.

        A live combat game on a human turn refreshes the menu
        (``/game status`` mid-fight, a plain quit…); a quit /
        resign / leave that closed the table hides it.
        """
        if not isinstance(reply, str):
            return None
        chat = getattr(message, "chat", None)
        platform = str(getattr(chat, "platform", "") or "")
        if platform not in _TELEGRAM_EDIT_PLATFORMS:
            return None
        chat_key = str(getattr(chat, "key", "") or "")
        try:
            if self._game_relay().get_relay_for_chat(chat_key) is not None:
                return None
        except Exception:  # noqa: BLE001 - relay lookup never eats a reply
            return None
        engine = self._game_engine()
        menu = _game_action_menu(engine, chat_key)
        if menu is not None:
            # A fresh menu supersedes a stale deferred hide.
            self._game_pending_menu_hides().discard(chat_key)
            self._game_menu_showing().add(chat_key)
            return menu
        if getattr(command, "kind", "") != "game":
            return None
        tail = str(getattr(command, "tail", "") or ""
                   ) or str(getattr(command, "arg", "") or "")
        verb = (tail or "").split(None, 1)[0].lower() if tail else ""
        if verb not in ("quit", "resign", "leave"):
            return None
        try:
            if engine.live(chat_key) is None:
                # The quit closed the table and the reply is the
                # final card as plain text — the same deferral as
                # the move path: when the card derives its strip,
                # the strip owns the message and the hide waits
                # for the next buttonless reply.
                if _game_text_derives_buttons(reply):
                    self._game_pending_menu_hides().add(chat_key)
                    return None
                self._game_menu_showing().discard(chat_key)
                return []
        except Exception:  # noqa: BLE001 - a dead lookup leaves the keyboard
            return None
        return None

    # ── Math Class ─────────────────────────────────────────────────────────
    def _math_handler(self) -> Any:
        """ONE MathCommandHandler per process, loaded from disk.

        A fresh handler per call would wipe problems, streaks,
        leaderboards and the ledger — the exact orphan bug /math had.
        The handler's state is saved after every command (best-effort;
        a save failure never breaks the reply).
        """
        handler = getattr(self, "_math_handler_obj", None)
        if handler is None:
            from ...games.math_commands import MathCommandHandler
            from ...games.math_persist import load_math_state

            handler = load_math_state() or MathCommandHandler()
            # D-1 (dead-things revival): ladder prestige persists
            # into the shared games db (context.db, the same db the
            # engine and achievements use) so profile/leaderboard
            # renders can read it back.
            try:
                handler.prestige_db = self.context.db
                handler.economy.prestige_db = self.context.db
            except Exception:  # noqa: BLE001 - prestige is garnish
                pass
            # Slice 40: the math league is group-scoped — the handler
            # resolves its league/season stores from the runtime
            # context (community dir), the same way prestige_db
            # above is injected.
            try:
                handler.league_context = self.context
            except Exception:  # noqa: BLE001 - league context is garnish
                pass
            self._math_handler_obj = handler
        return handler

    def _math_save(self, handler: Any) -> None:
        try:
            from ...games.math_persist import save_math_state

            save_math_state(handler)
        except Exception:  # noqa: BLE001 - persistence never breaks chat
            _log.warning("math state save failed", exc_info=True)

    def _post_math_round_closes(self, surface, key, message) -> None:  # type: ignore[no-untyped-def]
        """§34 PUSH: on a group cycle pass, post timed-round
        closes into the room the round ran in — on the cycle's
        next pass after the clock died, NOT on the member's next
        /math. One message per close, the same board the
        held-note path renders (_render_math_note). §33 gate at
        send time, like every system output — an unclaimed room
        gets no post; §31 quiet (defense autonomy off) stays
        silent the same way. Both diversions fall back to held
        notes, so the members still get their closes."""
        try:
            handler = self._math_handler()
            payloads = handler.peek_room_closes(key)
        except Exception:  # noqa: BLE001 - closes never break a turn
            _log.warning("math close drain failed", exc_info=True)
            return
        if not payloads:
            return
        settings = surface.store.settings(key)
        quiet = (settings.get("defense") or {}).get(
            "autonomy", True) is False
        # Silent hours (P3): game posts hold like every other
        # non-urgent system output — the closes divert to held
        # notes exactly as the §33/§31 diversions do, so no
        # result is ever lost to the quiet.
        if quiet or surface.rhythm_silent(key) \
                or not self._system_send_ok(
                    surface, key, message, "math close"):
            try:
                handler.fallback_room_closes(key)
                self._math_save(handler)
            except Exception:  # noqa: BLE001
                _log.warning("math close fallback failed",
                             exc_info=True)
            return
        posted: list = []
        for record in payloads:
            text = self._render_math_note(record)
            if not text:
                # Nothing renderable — ack it away rather than
                # retrying an empty post on every cycle pass.
                posted.append(record)
                continue
            # gapfix192 (posts): the close rides the same
            # exactly-once gate as every other system post —
            # the surface/key thread the room's bot standing
            # in, so a non-bot copy stands down when the bot
            # is verified present instead of doubling the
            # close. The ack-away below already handles the
            # stand-down: the record is consumed, not retried.
            if not self._claim_system_send(
                    message.chat, "math_close", text,
                    surface=surface, group_key=key):
                # The sibling sent this identical close — ack it
                # away here (it was already taken from the queue)
                # instead of sending a second copy.
                posted.append(record)
                continue
            try:
                self._send(message.chat, text)
                posted.append(record)
            except Exception:  # noqa: BLE001 - stays buffered;
                _log.warning("math close post failed",  # next pass retries
                             exc_info=True)
        if posted:
            try:
                handler.ack_room_closes(key, posted)
                self._math_save(handler)
            except Exception:  # noqa: BLE001
                _log.warning("math close ack failed", exc_info=True)

    def _control_math(self, tail: str, chat_key: str, *,
                      player: Any = None, kind: str = "dm",
                      is_owner: bool = True) -> str | None:
        """``/math`` — Math Class via the standalone handler.

        Returns ``None`` for the outsider-in-DM gate (conversation
        only, per social_gate — games are public in groups, not in
        DMs). Callers translate None into a fall-through (chat path)
        or an honest redirect (handle_control path).
        """
        from ..features import feature_enabled

        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        if not is_owner and kind == "dm":
            return None
        handler = self._math_handler()
        player_key = getattr(player, "key", "") or ""
        if not player_key:
            # The chat key is a player ONLY for a DM (the chat IS
            # the human there). In a group with no sender there is
            # no human to bill the round to — refuse honestly
            # instead of minting a profile for the chat itself
            # (the group-as-player shape).
            if str(kind).lower() == "dm":
                player_key = self._game_player_for_key(chat_key).key
            else:
                return ("i couldn't tell who you are in this chat, "
                        "so the round didn't register.")
        if str(kind).lower() == "group":
            # §34: stamp the room this member is playing in, so a
            # timed round started here can be closed back INTO
            # this room by the group cycle when its clock dies.
            try:
                handler.note_room(player_key, chat_key)
            except Exception:  # noqa: BLE001 - stamping never blocks play
                _log.warning("math room stamp failed", exc_info=True)
        # Verification gates math earning (credit() returns None for
        # unverified players). A chat sender IS a verified participant
        # — mark them so rewards aren't silently blocked.
        try:
            handler.economy.verify_member(player_key)
        except Exception:  # noqa: BLE001 - verification never blocks play
            _log.warning("math verify_member failed for %s", player_key)
        # §34: settle any timed rounds/duels whose clocks ran out
        # BEFORE this command is handled — on this pull path the
        # closes become held notices, and this member's own
        # notices ride this reply (handle() delivers them). The
        # group cycle drains the same settlement as room posts
        # (_post_math_round_closes): a room's close posts there
        # on the cycle's next pass, whichever path settles first.
        try:
            handler.sweep_rounds()
        except Exception:  # noqa: BLE001 - the sweep never blocks play
            _log.warning("math round sweep failed", exc_info=True)
        result = handler.handle(f"/math {tail or ''}".strip(), player_key,
                                room=chat_key)
        self._math_save(handler)
        if kind != "dm" and isinstance(result, dict) \
                and result.get("status") == "finished" \
                and result.get("duel_winner"):
            # A finished duel is a celebration moment (§21) —
            # fired for the room the duel was played in, through
            # the same gates as every expression post.
            fire = getattr(self, "_fire_expression", None)
            if fire is not None:
                from types import SimpleNamespace

                from ...social.chat.base import ChatKind, ChatRef

                try:
                    fire(SimpleNamespace(
                        chat=ChatRef.parse(chat_key,
                                           kind=ChatKind.GROUP),
                        message_id=""), "duel_win")
                except Exception:  # noqa: BLE001 - garnish only
                    pass
        # D-1 (dead-things revival): a ladder shout-out is a real
        # pinned group message now, not just a line in the reward
        # text. Send it as its own message and pin it (best-effort;
        # a refused pin never breaks the reply).
        if kind != "dm" and isinstance(result, dict):
            _prestige = (result.get("reward") or {}).get("prestige") or {}
            _shout = str(_prestige.get("shoutout_text") or "")
            if _shout:
                try:
                    from ...social.chat.base import ChatKind, ChatRef

                    _chat = ChatRef.parse(chat_key, kind=ChatKind.GROUP)
                    _sent = self._send(_chat, _shout)
                    _mid = str(getattr(_sent, "message_id", "") or "")
                    _adapter = self._group_adapter(_chat.platform)
                    _pin = getattr(_adapter, "admin_pin", None) \
                        if _adapter else None
                    if _pin is not None and _mid:
                        _pin(_chat, _mid)
                except Exception:  # noqa: BLE001 - garnish only
                    _log.debug("math shout-out pin failed",
                               exc_info=True)
        return self._render_math(result)

    @staticmethod
    def _render_math(result: Any) -> str:
        """Render a MathCommandHandler dict to a chat reply.

        Held notices (games-engine pass) ride the member's next
        reply — §34 round/duel closes swept by the clock, a duel
        that filled while they were away — rendered first, then
        the reply itself. The body renderer never returns empty.
        """
        body = RuntimeGamesMixin._render_math_body(result)
        notes = result.get("notes") if isinstance(result, dict) else None
        if not notes:
            return body
        blocks = [RuntimeGamesMixin._render_math_note(n)
                  for n in notes if isinstance(n, dict)]
        blocks = [b for b in blocks if b]
        if not blocks:
            return body
        return "\n\n".join(blocks + [body])

    @staticmethod
    def _render_math_note(note: dict) -> str:
        """One held notice → its board block (answer + working for
        closes, per §34 — the generator's own derivation, carried
        in the close record from creation)."""
        kind = note.get("kind")

        def _working(reveal: Any) -> list[str]:
            if not isinstance(reveal, dict):
                return []
            lines = []
            if reveal.get("solution"):
                lines.append(f"Worked solution: {reveal['solution']}")
            steps = reveal.get("solution_steps") or []
            for i, s in enumerate(steps[:10]):
                lines.append(f"  {i + 1}. {s}")
            return lines

        if kind == "round_close":
            p = note.get("problem") or {}
            lines = [f"⏰ Timed round closed — {p.get('question', '')}",
                     f"The answer was {p.get('answer')}."]
            lines.extend(_working(p))
            return "\n".join(lines)
        if kind == "set_close":
            lines = ["⏰ Your timed set closed — the unanswered "
                     "problems, with their working:"]
            for p in note.get("problems") or []:
                lines.append(f"• {p.get('question', '')} → "
                             f"{p.get('answer')}")
                lines.extend(_working(p))
            return "\n".join(lines)
        if kind == "duel_close":
            score = note.get("score") or {}
            lines = ["⏰ Your duel's clock ran out — it settles on "
                     "the score as it stands."]
            if score:
                lines.append("score: " + ", ".join(
                    f"{p} {s}" for p, s in score.items()))
            lines.append(f"🏁 winner: {note.get('duel_winner') or 'tie'}")
            reveal = note.get("reveal") or {}
            if reveal:
                lines.append(f"The live round was: "
                             f"{reveal.get('question', '')} → "
                             f"{reveal.get('answer')}")
                lines.extend(_working(reveal))
            return "\n".join(lines)
        if kind == "duel_filled":
            lines = [f"⚔️ {note.get('opponent', 'someone')} joined "
                     f"your duel — it's live! Same problems for both "
                     f"of you:"]
            for i, problem in enumerate(note.get("problems") or []):
                lines.append(f"Round {i + 1}: "
                             f"{problem.get('question', '')}")
            lines.append("Answer with /math duel_answer <your answer>.")
            return "\n".join(lines)
        if kind == "duel_invite_expired":
            return ("⌛ Your open duel expired before anyone joined "
                    "— /math duel open for a fresh code.")
        if kind == "queue_expired":
            return ("⌛ Your duel queue spot expired — /math duel "
                    "to queue again.")
        return ""

    @staticmethod
    def _render_math_body(result: Any) -> str:
        """Render a MathCommandHandler dict to a chat reply.

        Never returns empty — an unknown shape falls back to the
        handler's own message, then to a generic line, so a new
        result kind can never produce a silent reply.
        """
        if not isinstance(result, dict):
            return "🧮 math hiccup — try /math for a new problem."
        if not result.get("ok", False):
            # League results carry their message in "text" (both ok
            # and error shapes) — read it before falling back.
            msg = (result.get("message") or result.get("text")
                   or result.get("error") or "math hiccup")
            if result.get("error") == "cooldown" and result.get("wait_s") is not None:
                msg = f"{msg} Try again in {result['wait_s']}s."
            return f"🧮 {msg}"
        kind = result.get("kind", "")

        def _fmt_problem(problem: Any, prefix: str = "🧮") -> str:
            if not isinstance(problem, dict):
                return ""
            head = (f"{prefix} [{problem.get('tier', '?')}] "
                    f"{problem.get('topic', '')} — {problem.get('question', '')}")
            # The problem_id stays in state/journal only: the
            # open problem is held per member, so /math answer
            # matches without anyone quoting an id — internal
            # ids never print (owner, 2026-11-03).
            meta = f"⏱ {problem.get('time_limit_s', 60)}s"
            return f"{head}\n{meta}"

        if kind == "problem":
            lines = [_fmt_problem(result.get("problem") or {})]
            if result.get("daily"):
                lines[0] = lines[0].replace("🧮", "🧮 Daily challenge", 1)
            if result.get("adaptive_tier"):
                lines.append(f"your adaptive tier: {result['adaptive_tier']}")
            lines.append("Answer with /math answer <your answer>.")
            return "\n".join(lines)
        if kind == "result":
            lines = []
            if result.get("closed"):
                # §34 close: settled by the clock (or an earlier
                # answer) — this answer scored nothing; the close
                # states the answer with its working.
                lines.append(
                    "⏰ Round closed — time's up. "
                    f"The answer was {result.get('answer')}."
                    if result.get("expired") else
                    f"⏰ That round already settled. "
                    f"The answer was {result.get('answer')}.")
            elif result.get("correct"):
                lines.append(f"✅ Correct! The answer was {result.get('answer')}.")
            else:
                lines.append(f"❌ Not quite — the answer was {result.get('answer')}.")
            if result.get("solution"):
                lines.append(f"Worked solution: {result['solution']}")
            steps = result.get("solution_steps") or []
            if steps:
                shown = steps[:10]
                lines.append("\n".join(f"  {i + 1}. {s}"
                                       for i, s in enumerate(shown)))
                if len(steps) > len(shown):
                    lines.append(f"  … +{len(steps) - len(shown)} more steps")
            if result.get("reward_text"):
                lines.append(result["reward_text"])
            reward = result.get("reward") or {}
            if reward.get("paid"):
                lines.append(f"+🪙 {reward.get('coins', 0)}, "
                             f"+{reward.get('xp', 0)} XP")
            if result.get("streak"):
                lines.append(f"🔥 streak: {result['streak']}")
            adaptive = result.get("adaptive") or {}
            if adaptive.get("tier"):
                lines.append(f"adaptive tier: {adaptive['tier']}")
            if result.get("set_progress"):
                lines.append(f"set: {result['set_progress']}")
            if result.get("set_complete"):
                lines.append("🏁 Set complete — nice run.")
            if isinstance(result.get("next_problem"), dict):
                lines.append("")
                lines.append(_fmt_problem(result["next_problem"],
                                          prefix="➡️ next"))
                lines.append("Answer with /math answer <your answer>.")
            held = result.get("held_explanation") or {}
            if held:
                lines.append(f"💡 {held.get('author', 'someone')} "
                             f"explained this one: "
                             f"{held.get('text', '')}")
                lines.append("If it helped: /math upvote")
            return "\n".join(lines)
        if kind == "leaderboard":
            lines = ["🏆 Math leaderboard"]
            leaders = result.get("leaders") or []
            if leaders:
                from ...social.chat.output_style import render_table
                lines.append(render_table(
                    ["#", "Player", "W", "L", "Best streak"],
                    [[str(i + 1), str(row.get('player')),
                      str(row.get('wins', 0)), str(row.get('losses', 0)),
                      str(row.get('best_streak', 0))]
                     for i, row in enumerate(leaders)],
                    aligns=["right", "left", "right", "right", "right"]))
            you = result.get("you") or {}
            if you:
                lines.append(f"you: {you.get('wins', 0)}W / "
                             f"{you.get('losses', 0)}L, best streak "
                             f"{you.get('best_streak', 0)}")
            if len(lines) == 1:
                lines.append("No solvers yet — be the first with /math.")
            return "\n".join(lines)
        if kind == "streak":
            return (f"🔥 streak: {result.get('streak', 0)} "
                    f"(best {result.get('best_streak', 0)}) · "
                    f"tier: {result.get('adaptive_tier', '?')} · "
                    f"{result.get('wins', 0)}W / {result.get('losses', 0)}L\n"
                    f"{result.get('next', '')}")
        if kind == "duel":
            # No duel_id anywhere in member text (internal ids
            # never print): matching is state-held — the bot holds
            # each member's open duel and current round, so answers
            # quote nothing back (games-engine pass).
            lines = [f"⚔️ Duel — "
                     f"{' vs '.join(result.get('players') or [])}"]
            for i, problem in enumerate(result.get("problems") or []):
                lines.append(f"Round {i + 1}: {problem.get('question', '')}")
            lines.append("Answer with /math duel_answer <your answer> — "
                         "first correct answer wins each round.")
            return "\n".join(lines)
        if kind == "duel_open":
            # The join CODE is the one human handle a member ever
            # quotes — short, unambiguous, single-use, by design.
            lines = ["⚔️ Open duel — anyone can take seat 2, from "
                     "any chat on any platform:"]
            lines.append(f"  /math join {result.get('join_code', '')}")
            for i, problem in enumerate(result.get("problems") or []):
                lines.append(f"Round {i + 1}: {problem.get('question', '')}")
            lines.append("Share the code — the duel clock starts "
                         "when someone joins (the code lives 1 hour).")
            return "\n".join(lines)
        if kind == "duel_queue":
            return ("⏳ You're in the duel queue — the first "
                    "compatible player, on any platform, pairs with "
                    "you and the duel opens here. "
                    "/math duel cancel to leave.")
        if kind == "timed_set":
            lines = [f"⏱ Timed set — {result.get('tier', '?')} · "
                     f"{result.get('seconds', 300)}s for "
                     f"{len(result.get('problems') or [])} problems"]
            if result.get("set_progress"):
                lines.append(f"set: {result['set_progress']}")
            for i, problem in enumerate(result.get("problems") or []):
                lines.append(f"{i + 1}. {problem.get('question', '')}")
            lines.append("Answer each with /math answer <answer> — "
                         "I'll advance through the set.")
            return "\n".join(lines)
        if kind == "teaching":
            # No explanation_id in member text (internal ids never
            # print): upvotes resolve through the held explanation
            # a member has in front of them.
            return f"📝 {result.get('message', 'Explanation posted.')}"
        if kind == "upvote":
            if result.get("paid"):
                return (f"👍 Upvoted — author earned +{result.get('coins', 0)} "
                        f"coins, +{result.get('xp', 0)} XP "
                        f"(total upvotes: {result.get('upvotes', 0)}).")
            return f"👍 {result.get('message', 'Upvote counted.')}"
        if kind == "balance":
            balance = result.get("balance") or {}
            lines = [f"Math balance: 🪙 {balance.get('coins', 0)} · "
                     f"{balance.get('xp', 0)} XP"]
            entries = result.get("entries") or []
            for entry in entries[-5:]:
                lines.append(f"  {entry.get('reason', '')}: "
                             f"+{entry.get('amount_coins', 0)} 🪙 / "
                             f"+{entry.get('amount_xp', 0)}xp")
            if result.get("disclaimer"):
                lines.append(result["disclaimer"])
            return "\n".join(lines)
        # Duel-round results carry no "kind" — they carry correct/round.
        if "correct" in result and "round" in result:
            if result.get("correct"):
                lines = [f"✅ Round {result.get('round')} won!"]
                if result.get("score"):
                    score = result["score"]
                    lines.append("score: " + ", ".join(
                        f"{p} {s}" for p, s in score.items()))
                if result.get("status") == "finished":
                    lines.append(f"🏁 Duel finished — winner: "
                                 f"{result.get('duel_winner') or 'tie'}")
                if (result.get("reward") or {}).get("paid"):
                    reward = result["reward"]
                    lines.append(f"+🪙 {reward.get('coins', 0)}, "
                                 f"+{reward.get('xp', 0)} XP")
                return "\n".join(lines)
            return f"❌ {result.get('message', 'Not quite.')}"
        if kind.startswith("league_"):
            # Slice 40: league results carry a pre-rendered "text"
            # board — the handler already did the formatting.
            return str(result.get("text") or result.get("message") or
                       "🧮 math league.")
        # Generic fallback: surface the handler's own message / fields.
        if result.get("message"):
            return f"🧮 {result['message']}"
        return f"🧮 math: {kind or 'done'}"

    # ── NPCs & the game master ─────────────────────────────────────────────
    def _npc_gamemaster(self) -> Any:
        """A GameMaster wired to the games NPC store and the game LLM
        bridge (None when no model is connected — the template forge
        keeps everything playable offline)."""
        from ...games.gamemaster import GameMaster
        from ...games.npc import NPCStore
        return GameMaster(NPCStore(),
                          suggest=self._game_suggest("character_dialogue"),
                          narration_suggest=self._game_suggest("arena_narration"))

    def _npc_game_id(self, chat_key: str) -> tuple[str | None, str]:
        """(game_id, error). The NPC cast belongs to the live game in
        this chat — no live game, no cast to talk to."""
        engine = self._game_engine()
        live = engine.live(chat_key)
        if live is None:
            return None, ("no live game in this chat — start one with "
                          "/game <name>, then meet its cast.")
        return live.game, ""

    def _control_npc(self, tail: str, chat_key: str) -> str:
        """NPC cast commands: /npc list | talk <name> <msg> | mood <name>."""
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        game_id, err = self._npc_game_id(chat_key)
        if game_id is None:
            return err
        gm = self._npc_gamemaster()
        cast = gm.ensure_cast(game_id)
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        if verb in ("list", ""):
            lines = [f"🎭 cast of {game_id}:"]
            for npc in cast:
                lines.append(
                    f"  • {npc.name} — {npc.mood_word()} "
                    f"({npc.voice_style or 'natural voice'})")
            lines.append("  /npc talk <name> <message> — speak to one of them")
            return "\n".join(lines)

        if verb == "mood":
            name = rest.strip()
            if not name:
                return "usage: /npc mood <name>"
            npc = gm.store.find_by_name(game_id, name)
            if npc is None:
                return f"no NPC named {name!r} in {game_id}."
            m = npc.mood
            traits = ", ".join(f"{k}={v:.2f}"
                               for k, v in sorted(npc.personality.items()))
            return (f"🎭 {npc.name} — feeling {npc.mood_word()}\n"
                    f"   mood: valence {m['valence']:+.2f} · "
                    f"arousal {m['arousal']:.2f} · trust {m['trust']:.2f}\n"
                    f"   traits: {traits or '—'}\n"
                    f"   wants: {'; '.join(npc.goals) or '—'}\n"
                    f"   memories kept: {len(npc.memory)}")

        if verb == "talk":
            bits = rest.split(None, 1)
            if len(bits) < 2:
                return "usage: /npc talk <name> <message>"
            name, message = bits
            npc = gm.store.find_by_name(game_id, name)
            if npc is None:
                return f"no NPC named {name!r} in {game_id}."
            reply = gm.npc_speak(npc, message)
            # the exchange becomes a memory (low salience — chatter)
            npc.remember(f"Talked with the player: {message[:120]}",
                         salience=0.3)
            npc.react(message, {"arousal": 0.05})
            gm.store.save(npc)
            return f"🎭 {npc.name}: {reply}"

        return ("usage: /npc list · /npc talk <name> <message> · "
                "/npc mood <name>")

    def _game_send_media(self, chat_key: str, path: str,
                         caption: str) -> bool:
        """Send a game-rendered image into the chat; True when a real
        bubble landed (A3: the laser frame).

        Delivery goes through the gateway adapter's ``send_media`` —
        the same path as :meth:`_deliver_face_image`. The engine only
        claims the frame was sent on True; False means no transport
        and the engine falls back to naming the file. Never raises.
        """
        try:
            ref = self._ref_from_key(chat_key)
            gateway = (getattr(self.context, "extras", None) or {}).get(
                "gateway")
            if gateway is not None and ref.platform in getattr(
                    gateway, "adapters", {}):
                from pathlib import Path

                from ...social.chat.base import MediaRef

                adapter = gateway._adapter_for(ref.platform)
                if adapter is not None:
                    mime = {".png": "image/png", ".jpg": "image/jpeg",
                            ".jpeg": "image/jpeg",
                            ".webp": "image/webp"}.get(
                        Path(path).suffix.lower(), "image/png")
                    result = adapter.send_media(
                        ref, MediaRef(path=str(path), kind="image",
                                      mime=mime),
                        caption=caption[:1024])
                    ok = (result.get("ok") if isinstance(result, dict)
                          else getattr(result, "ok", False))
                    if ok:
                        return True
        except Exception as e:  # noqa: BLE001 - delivery is best-effort
            record_failure(
                "runtime_games.RuntimeGamesMixin._game_send_media", e)
        return False

    def _deliver_face_image(self, chat_key: str, path: str,
                            caption: str) -> str:
        """Send an image back into the chat; reply text.

        Delivery goes through the gateway adapter's ``send_media``.
        The reply only claims the image landed when a real bubble did;
        when there is no transport, the artifact's path is named
        rather than dropped — the same contract as
        ``_deliver_voice_note``. Never raises.
        """
        try:
            ref = self._ref_from_key(chat_key)
            gateway = (getattr(self.context, "extras", None) or {}).get(
                "gateway")
            if gateway is not None and ref.platform in getattr(
                    gateway, "adapters", {}):
                from pathlib import Path

                from ...social.chat.base import MediaRef

                adapter = gateway._adapter_for(ref.platform)
                if adapter is not None:
                    mime = {".png": "image/png", ".jpg": "image/jpeg",
                            ".jpeg": "image/jpeg",
                            ".webp": "image/webp"}.get(
                        Path(path).suffix.lower(), "image/png")
                    result = adapter.send_media(
                        ref, MediaRef(path=str(path), kind="image",
                                      mime=mime),
                        caption=caption[:1024])
                    ok = (result.get("ok") if isinstance(result, dict)
                          else getattr(result, "ok", False))
                    if ok:
                        return ""
        except Exception as e:  # noqa: BLE001 - delivery is best-effort
            record_failure(
                "runtime_games.RuntimeGamesMixin._deliver_face_image", e)
        return f"🖼️ image ready: {path}"

    def _control_charagent(self, tail: str, chat_key: str) -> str:
        """Character agents: /charagent list | create <name> [trait=0.8 ...]
        [lora=<path>] [face=<ref>] | talk <name> <message> | lora <name> [path|none]
        | face <name> [ref|none] | swap <name> <target image>
        | play <game> <name...> | forget <name>."""
        from pathlib import Path

        from ...characters import (
            AgentSeat,
            Character,
            CharacterStore,
            converse,
            run_agent_match,
        )
        from ...characters.specialists import face_for, lora_for
        store = CharacterStore()
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        if verb == "list":
            chars = store.all()
            if not chars:
                return ("no characters yet — create one:\n"
                        "/charagent create Zara witty=0.9 bold=0.6")
            return "\n".join(
                f"🎭 {c.name} — {', '.join(sorted(c.persona)[:4]) or 'no traits'}"
                f"{' · voice: ' + c.voice_name if c.voice_name else ''}"
                f"{' · lora: ' + Path(c.lora_file).name if c.lora_file else ''}"
                f"{' · face: ' + Path(c.face_ref).name if c.face_ref else ''}"
                for c in chars)

        if verb == "create":
            bits = rest.split()
            if not bits:
                return ("usage: /charagent create <name> [trait=0.0-1.0 ...] "
                        "[lora=<path to .gguf>] [face=<ref in the vault>]")
            name = bits[0]
            if store.get_by_name(name):
                return f"🎭 {name} already exists."
            persona: dict[str, float] = {}
            lora_arg = ""
            face_arg = ""
            for b in bits[1:]:
                if "=" in b:
                    k, v = b.split("=", 1)
                    if k.strip().lower() == "lora":
                        lora_arg = v.strip()
                        continue
                    if k.strip().lower() == "face":
                        face_arg = v.strip()
                        continue
                    try:
                        persona[k.strip()] = max(0.0, min(1.0, float(v)))
                    except ValueError as _partner_exc:
                        record_failure("runtime_games.RuntimeGamesMixin._control_charagent", _partner_exc)
            c = Character(name=name, persona=persona)
            lora_note = ""
            if lora_arg:
                c.lora_file = lora_arg
                check = lora_for(c)
                if check.get("ok"):
                    lora_note = (f"\n🔌 LoRA adapter: "
                                 f"{Path(lora_arg).name} — validated")
                else:
                    lora_note = (f"\n🔌 LoRA adapter named: {lora_arg}\n"
                                 f"⚠️ {check.get('reason')} — talk falls "
                                 f"back to the shared base until it lands")
            face_note = ""
            if face_arg:
                c.face_ref = face_arg
                check = face_for(c)
                if check.get("ok"):
                    face_note = (f"\n🖼️ Face reference: "
                                 f"{Path(face_arg).name} — validated")
                else:
                    face_note = (f"\n🖼️ Face reference named: {face_arg}\n"
                                 f"⚠️ {check.get('reason')} — swap falls "
                                 f"back to the target as-is until it lands")
            store.save(c)
            return (f"🎭 {name} is alive. Talk to them:\n"
                    f"/charagent talk {name} hello{lora_note}{face_note}")

        if verb == "talk":
            bits = rest.split(None, 1)
            if len(bits) < 2:
                return "usage: /charagent talk <name> <message>"
            c = store.get_by_name(bits[0])
            if c is None:
                return f"no character named '{bits[0]}'."
            suggest = (self._game_suggest("character_dialogue")
                       or getattr(self.context, "suggest", None))
            graph = _charagent_graph(store)
            dlg = converse("You are Devon, a warm AI companion.",
                           c, bits[1], suggest, rounds=1, graph=graph)
            store.save(c)
            _charagent_save_graph(store, graph)
            last = dlg.turns[-1] if dlg.turns else None
            if last is None:
                return "…"
            line = last.text or ""
            reply = f"🎭 {c.name}: {line}"
            # LoRA wall (lane 65): an adapter was named but could not
            # speak — the line came from the brain or the fallback, and
            # the owner is told why, not left wondering. When the
            # adapter DID speak, the reply stays clean.
            lora_status = getattr(c, "_last_lora_status", {}) or {}
            if (c.lora_file or "").strip() and not lora_status.get("ok"):
                reply += (f"\n🔌 LoRA: "
                          f"{lora_status.get('reason') or 'unavailable'}")
            if line and c.voice_name:
                # Voice rung (audit gap R1-44): a character with a
                # cloned voice speaks their line. The voice note IS
                # the reply when it lands; a failed render falls back
                # to the text reply and names the wall.
                path, backend, reason = _character_voice_audio(c, line)
                if path:
                    deliver = getattr(self, "_deliver_voice_note", None)
                    if callable(deliver):
                        return deliver(chat_key, path, reply, backend)
                    # No voice transport on this runtime — the audio
                    # exists; name it rather than dropping it.
                    return f"{reply}\n🔊 {path}"
                return f"{reply}\n🔇 voice: {reason}"
            return reply

        if verb == "lora":
            # Name / show / clear a character's persona LoRA adapter.
            # Setting a name never needs the file to exist yet — the
            # file may land later, and talk falls back honestly until
            # then. Validation runs at set/show time and says so.
            bits = rest.split(None, 1)
            if not bits:
                return ("usage: /charagent lora <name> [path to .gguf|none] "
                        "— show the adapter, or set/clear it")
            c = store.get_by_name(bits[0])
            if c is None:
                return f"no character named '{bits[0]}'."
            if len(bits) == 1:
                if not (c.lora_file or "").strip():
                    return (f"🎭 {c.name} has no LoRA adapter named — "
                            f"set one:\n/charagent lora {c.name} "
                            "<path to .gguf>")
                check = lora_for(c)
                serving = ""
                try:
                    from ...llm.local_server import lora_server_status

                    st = lora_server_status(c.lora_file)
                    if st.get("serving"):
                        serving = f"\n🔌 serving at {st['url']}"
                except Exception:  # noqa: BLE001 - status is a nicety
                    pass
                if check.get("ok"):
                    return (f"🎭 {c.name} · LoRA "
                            f"{Path(c.lora_file).name} — validated{serving}")
                return (f"🎭 {c.name} · LoRA {c.lora_file} — "
                        f"{check.get('reason')}{serving}")
            arg = bits[1].strip()
            if arg.lower() == "none":
                c.lora_file = ""
                store.save(c)
                return (f"🎭 {c.name} LoRA adapter cleared — the shared "
                        "base answers from now on.")
            c.lora_file = arg
            store.save(c)
            check = lora_for(c)
            if check.get("ok"):
                return (f"🎭 {c.name} LoRA adapter set: "
                        f"{Path(arg).name} — validated.")
            return (f"🎭 {c.name} LoRA adapter named: {arg}\n"
                    f"⚠️ {check.get('reason')} — talk falls back to the "
                    "shared base until it lands.")

        if verb == "face":
            # Name / show / clear a character's face reference.
            # Setting a name never needs the file to exist yet — the
            # file may land in the vault later, and swap falls back
            # honestly until then. Validation runs at set/show time
            # and says so.
            bits = rest.split(None, 1)
            if not bits:
                return ("usage: /charagent face <name> [ref in the vault|none] "
                        "— show the face reference, or set/clear it")
            c = store.get_by_name(bits[0])
            if c is None:
                return f"no character named '{bits[0]}'."
            if len(bits) == 1:
                if not (c.face_ref or "").strip():
                    return (f"🎭 {c.name} has no face reference named — "
                            f"set one:\n/charagent face {c.name} "
                            "<ref in the vault>")
                check = face_for(c)
                if check.get("ok"):
                    return (f"🎭 {c.name} · face "
                            f"{Path(c.face_ref).name} — validated")
                return (f"🎭 {c.name} · face {c.face_ref} — "
                        f"{check.get('reason')}")
            arg = bits[1].strip()
            if arg.lower() == "none":
                c.face_ref = ""
                store.save(c)
                return (f"🎭 {c.name} face reference cleared — swaps fall "
                        "back to the target as-is from now on.")
            c.face_ref = arg
            store.save(c)
            check = face_for(c)
            if check.get("ok"):
                return (f"🎭 {c.name} face reference set: "
                        f"{Path(arg).name} — validated.")
            return (f"🎭 {c.name} face reference named: {arg}\n"
                    f"⚠️ {check.get('reason')} — swap falls back to the "
                    "target as-is until it lands.")

        if verb == "swap":
            # The face rung's live call site: put the character's face
            # onto a target image through the guarded swap and deliver
            # the render. On any wall the target goes out as-is (the
            # ladder's character_face code rung) with the reason named
            # in the reply text — never silence, never a crash.
            bits = rest.split(None, 1)
            if len(bits) < 2:
                return ("usage: /charagent swap <name> <target image> — "
                        "put the character's face on the image")
            c = store.get_by_name(bits[0])
            if c is None:
                return f"no character named '{bits[0]}'."
            target = bits[1].strip()
            if not os.path.isfile(target):
                return f"🎭 {c.name}: target not found: {target}"
            path, sidecar, reason = _character_face_image(c, target)
            deliver = getattr(self, "_deliver_face_image", None)
            if path:
                if callable(deliver):
                    caption = f"🎭 {c.name} — face-swapped"
                    if sidecar:
                        caption += f" · sidecar: {sidecar}"
                    return deliver(chat_key, path, caption)
                return f"🎭 {c.name} — face-swapped: {path}"
            if callable(deliver):
                deliver(chat_key, target,
                        f"🎭 {c.name} — face swap failed")
            return (f"🎭 {c.name}: face swap failed: {reason}\n"
                    f"target as-is: {target}")

        if verb == "play":
            bits = rest.split()
            if len(bits) < 2:
                return ("usage: /charagent play <game> <name...> — "
                        "Devon + characters play a real match")
            game_name, names = bits[0], bits[1:]
            chars = []
            for n in names:
                c = store.get_by_name(n)
                if c is None:
                    return f"no character named '{n}'."
                chars.append(c)
            seats = [AgentSeat(kind="brain")] + [
                AgentSeat(kind="character", character=c) for c in chars]
            suggest = getattr(self.context, "suggest", None)
            try:
                res = run_agent_match(game_name, seats, suggest,
                                      store=store, max_turns=120)
            except ValueError as e:
                return f"🎲 {e}"
            except Exception as e:  # noqa: BLE001
                return f"🎲 match failed: {e}"
            tail_lines = res.transcript[-14:]
            return ("🎲 " + game_name + " — Devon vs "
                    + ", ".join(c.name for c in chars) + "\n"
                    + "\n".join(tail_lines))

        if verb == "forget":
            c = store.get_by_name(rest.strip())
            if c is None:
                return f"no character named '{rest.strip()}'."
            store.delete(c.id)
            return f"🎭 {c.name} is gone."

        return ("usage: /charagent list · create <name> [trait=0.8] "
                "[lora=<path>] [face=<ref>] · talk <name> <msg> · "
                "lora <name> [path|none] · face <name> [ref|none] · "
                "swap <name> <image> · play <game> <names...> · forget <name>")

    def _control_dm(self, tail: str, chat_key: str) -> str:
        """DM persona: /dm [mood <m>] | say <text> | intro — the narrator
        speaks in its own voice, in the table's current mood."""
        from ..features import feature_enabled
        if not feature_enabled(self.context, "games"):
            return "games are off. /features games on"
        game_id, err = self._npc_game_id(chat_key)
        if game_id is None:
            return err
        from ...games.gamemaster import DM_MOODS
        gm = self._npc_gamemaster()
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb in ("", "mood") and not rest:
            cur = gm.get_dm_mood(game_id)
            return (f"🎲 DM mood for {game_id}: {cur}\n"
                    f"   /dm mood <{'|'.join(DM_MOODS)}> — set the voice\n"
                    f"   /dm say <text> — the DM speaks it in its voice\n"
                    f"   /dm intro — the DM sets the scene for this table")
        if verb == "say":
            if not rest.strip():
                return "usage: /dm say <text> — the DM speaks it in its voice."
            line = gm.narrate(game_id, rest.strip())
            return f"🎲 {line}" if line else "the DM has no words for that."
        if verb == "intro":
            engine = self._game_engine()
            live = engine.live(chat_key)
            if live is None:
                return "no live game here — start one first."
            names = ", ".join(p.name for p in live.players) or "no one yet"
            scene = (f"the table is set for {live.game}: {names} "
                     f"take their seats")
            line = gm.narrate(game_id, scene)
            return f"🎲 {line}" if line else scene
        if verb == "mood":
            try:
                mood = gm.set_dm_mood(game_id, rest)
            except ValueError as exc:
                return str(exc)
            # show off the new voice immediately
            sample = gm.narrate(game_id, "the mood in the room shifts")
            return f"🎲 DM mood for {game_id}: {mood}\n{sample}"
        # back-compat: "/dm grim" still sets the mood directly
        try:
            mood = gm.set_dm_mood(game_id, verb)
        except ValueError:
            return (f"unknown /dm command {verb!r} — try /dm mood "
                    f"<{'|'.join(DM_MOODS)}> · /dm say <text> · /dm intro")
        sample = gm.narrate(game_id, "the mood in the room shifts")
        return f"🎲 DM mood for {game_id}: {mood}\n{sample}"

    # ── games ────────────────────────────────────────────────────────────────
    def _game_engine(self) -> Any:
        """The multi-player GameEngine — ONE instance serves every platform
        at once. It never touches a platform: it sees chat keys, sender
        keys and a send callback, and the gateway feeds it inbound text."""
        engine = getattr(self, "_game_engine_obj", None)
        if engine is None:
            from ...games.engine import GameEngine

            engine = GameEngine(
                self.context,
                send=self._game_send,
                # A3: the laser frame (and any game-rendered image)
                # rides the gateway media path — the engine drains
                # ``_pending_media`` through this callback.
                send_media=self._game_send_media,
                suggest=self._game_suggest("character_tactics"),
                dm_suggest=self._game_suggest("arena_narration"),
                # §33, unified (groupdup): the engine's autonomous
                # emissions are gated per chat key, and blocked
                # rooms are reaped by the sweep — the tick can no
                # longer play in a group the commands refuse.
                blocked=self._group_system_blocked,
                # Send-health gate: a chat the bot cannot SEND into
                # never has its turn clock ticked and never emits —
                # the game pauses instead of forfeiting a player
                # for the bot's own silence.
                send_blocked=self._is_send_blocked,
            )
            # Group economy bridge (P2): in-group game coins land
            # in the group's purse too — one purse for group play.
            engine.coin_sink = self._group_coin_sink
            # Wager integrity: group rooms stake the group economy
            # estate itself (debits AND credits), every other room
            # plays against the games wallet.
            engine.purse_source = self._group_wager_purse
            # Live game table (doc 8 P4): every table event keeps
            # the room's living card revised in place.
            engine.table_sink = self._game_table_sink
            # character/brain agent seats play through the live engine
            try:
                from ...characters import CharacterStore, register_with_engine
                register_with_engine(
                    engine, CharacterStore(),
                    suggest=self._game_suggest("character_tactics"))
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._game_engine", e)
            # guess-the-song's listening-party bridge (slice 39): the
            # game reads the live party from THIS runtime's party
            # store (its community dir), not the store default —
            # without the install the game only sees parties in the
            # default location. Fail-soft: a missing bridge just
            # means bank rounds.
            try:
                from ...games.games.easy import (
                    DefaultGuessSongPartyBridge,
                    install_guesssong_party_bridge,
                )
                install_guesssong_party_bridge(
                    DefaultGuessSongPartyBridge(self.context))
            except Exception as e:
                record_failure(
                    "runtime_games.RuntimeGamesMixin._game_engine."
                    "guesssong_bridge", e)
            self._game_engine_obj = engine
        return engine

    def _game_relay(self) -> Any:
        """The game relay system — one per engine, so the ticker reaps
        expired invites and every platform shares the same relay table."""
        return self._game_engine().relay

    @contextmanager
    def _muted_table_card(self, *, when: bool = True):  # type: ignore[no-untyped-def]
        """Mute the living table card for one turn.

        A turn that owns its one message — a slots quickstart or a
        slots rematch ends in a live-session render — must not let
        the table card post or revise mid-turn: the card would be a
        second send beside the session message, and the table never
        survives the turn (a slots spin always settles), so the card
        is pure noise there.  The flag restores on exit, exceptions
        included; a turn that never mutes (``when=False``) is a
        no-op.  The sink still retires a pre-existing card when the
        room finishes (see :meth:`_game_table_sink`), so a table
        opened by hand before this turn never lingers as "active".
        """
        if not when:
            yield
            return
        old = getattr(self, "_table_card_muted", False)
        self._table_card_muted = True
        try:
            yield
        finally:
            self._table_card_muted = old

    def _game_table_sink(self, room: Any, event: str) -> None:
        """Engine table sink (doc 8 P4): publish/revise the room's
        live-table living card through the runtime's card host.
        Relay virtual rooms have no single chat to hold a card —
        their fan-out stays the relay's own sends. Best-effort by
        the engine's contract: a card failure never breaks a game.

        Muted turns (a slots quickstart / rematch — see
        :meth:`_muted_table_card`) post nothing: the turn's one
        message is the live-session render.  The one exception is
        the room's finish: a card that already exists — a table
        opened by hand before this turn — still gets its terminal
        revise, so it never lingers as "active"; a table this turn
        opened never publishes a card at all.
        """
        if str(getattr(room, "chat_key", "")).startswith("relay:"):
            return
        if getattr(self, "_table_card_muted", False):
            if event != "finished":
                return
            from ...games.table import build_table_card

            try:
                card = build_table_card(self._game_engine(), room)
            except Exception:
                # The retire is best-effort (the sink's contract:
                # a card failure never breaks a game) — log and
                # leave the stale card to the next hand event.
                _log.debug("muted table-card retire skipped",
                           exc_info=True)
                return
            if self._living_card_host().store.get(card.card_id) is None:
                return
        from ...games.table import sync_table_card, sync_table_card_queued
        from ...social.chat.base import ChatRef

        chat_key = str(room.chat_key)
        chat = ChatRef(
            platform=room.platform,
            chat_id=chat_key.split(":", 1)[1] if ":" in chat_key
            else chat_key)
        # The clock tick rides the queued verb (the ticker never
        # waits on the network); every other event — move, finish,
        # start — keeps the synchronous sync, because a final
        # render must land, not queue.
        if event == "tick":
            sync_table_card_queued(self._living_card_host(),
                                   self._game_engine(), room, chat)
        else:
            sync_table_card(self._living_card_host(),
                            self._game_engine(), room, chat)
        if event == "started":
            self._start_table_ticker(chat_key)

    def _start_table_ticker(self, chat_key: str) -> None:
        """Start the clock that keeps a live table's card ticking
        between game events (the countdown otherwise only moves on
        a move).  One ticker per chat; a dead one is replaced on
        the next game's "started" event."""
        tickers = getattr(self, "_table_tickers", None)
        if tickers is None:
            tickers = self._table_tickers = {}
        current = tickers.get(chat_key)
        if current is not None and current.is_alive():
            return
        from ...games.table import FAST_TICK_SECONDS, TABLE_TICK_SECONDS, TableCardTicker

        def _forget(ticker):
            tickers.pop(chat_key, None)

        # A game with a live move clock (arena's 120s, any duel)
        # ticks every second so the countdown visibly decrements
        # 120, 119, 118 … — the 5s cadence is what made it jump
        # 119 → 113.  Tables with no clock keep the slow cadence.
        engine = self._game_engine()
        room = engine.live(chat_key) if engine is not None else None
        game = (engine.games.get(room.game)
                if room is not None and engine is not None else None)
        interval = (FAST_TICK_SECONDS
                    if game is not None
                    and float(getattr(game, "move_timeout", 0) or 0) > 0
                    else TABLE_TICK_SECONDS)
        ticker = TableCardTicker(
            engine, self._game_table_sink,
            self._living_card_host(), chat_key,
            interval=interval, on_stop=_forget)
        tickers[chat_key] = ticker
        ticker.start()

    def _relay_send(self, chat_key: str, text: str, *,
                    buttons=None) -> bool:
        """Send to a relay chat on its own platform. Chat keys are
        ``platform:chat_id`` — never assume telegram.  Buttons ride
        the same gateway contract as any surface (platforms
        without them ignore the keyboard)."""
        if self._group_system_blocked(chat_key):
            # §33: a relay board is a proactive system post —
            # it never lands in an unclaimed group.
            return False
        platform = (chat_key or "").partition(":")[0].strip() or "telegram"
        try:
            result = self.gateway.send(platform, chat_key, text,
                                       buttons=buttons)
            return bool(getattr(result, "ok", False))
        except Exception:  # noqa: BLE001
            _log.warning("relay send failed for %s", chat_key,
                         exc_info=True)
            return False

    @staticmethod
    def _resolve_invite_target(inviter_chat_key: str,
                               to_label: str) -> str | None:
        """Best-effort chat key for a direct invite DM on the inviter's
        own platform. Returns None when the label can't be resolved
        (then the invite code is the delivery mechanism)."""
        label = (to_label or "").strip()
        if not label:
            return None
        platform = (inviter_chat_key or "").partition(":")[0].strip()
        if platform == "telegram":
            return f"telegram:{label.lstrip('@')}"
        if platform == "whatsapp":
            digits = "".join(c for c in label if c.isdigit())
            # a phone number → DM chat; the adapter normalizes the JID
            if len(digits) >= 7:
                return f"whatsapp:{digits}"
            return None
        if platform == "discord":
            digits = "".join(c for c in label if c.isdigit())
            if len(digits) >= 5:
                return f"discord:{digits}"
            return None
        return None

    def _game_suggest(self, job: str = "") -> Callable[[str], str] | None:
        """Optional LLM brain for the game AI — the same router the legacy
        bridge used. Without one the AI plays seeded deterministic moves,
        which is fully functional on its own.

        ``job`` names a models-into-classes ladder job
        (``character_dialogue`` / ``character_tactics`` /
        ``arena_narration``). A named job resolves through the ladder:
        the returned fn is the candidate GENERATOR (the brain), never
        the rung — the rung is the job's specialist (the NPC's learned
        line scorer for dialogue, the learned combat policy for
        tactics, the narration line scorer for narration), decided
        where the decision is made. Dialogue and narration get the
        generator whenever a brain exists (the scorer picks its
        candidates); tactics gets None (the brain never picks an
        action as a rung). An empty job keeps the
        exact legacy behaviour (brain if a router exists, else None)
        for callers that predate the ladder.
        """
        router = getattr(self.context, "router", None)
        if router is None:
            return None

        def _legacy(prompt: str) -> str:
            from ...llm.base import Message

            response = brain_for(self.context).chat(
                [Message(role="user", content=prompt)], task_kind="chat")
            return getattr(response, "text", "") or ""

        if not job:
            return _legacy
        from ...core.profile import detect_profile
        from ...llm.ladder import resolve

        res = resolve(job, profile=detect_profile(),
                      brain=brain_for(self.context))
        return res.suggest

    #: Gateway errors that mean the bot has lost the right to SEND
    #: into the chat (Telegram 400/403). A rights failure is not a
    #: transient blip: it pages the owner and marks the chat
    #: send-blocked until a send succeeds again. Anything else is
    #: a WARN only — the game keeps ticking.
    _SEND_RIGHTS_MARKERS = ("not enough rights", "bot was blocked",
                            "bot was kicked")

    def _game_send_blocked(self) -> dict[str, dict[str, Any]]:
        """Per-chat send-blocked registry (chat_key -> error + ts).

        Lives on the instance dict under a DIFFERENT key than this
        accessor's name (storing it under ``_game_send_blocked``
        would shadow the method with the dict); never raises.
        """
        store = self.__dict__.get("_game_send_blocked_chats")
        if not isinstance(store, dict):
            store = self.__dict__["_game_send_blocked_chats"] = {}
        return store

    def _is_send_blocked(self, chat_key: str) -> bool:
        """True when a rights failure marked this chat send-blocked."""
        try:
            return bool(chat_key) and chat_key in self._game_send_blocked()
        except Exception:  # noqa: BLE001 - a dead gate must not stall a game
            return False

    def _mark_send_blocked(self, chat_key: str, error: str) -> None:
        # Never breaks a send.
        with suppress(Exception):
            self._game_send_blocked()[chat_key] = {
                "error": error or "", "at": time.time()}

    def _clear_send_blocked(self, chat_key: str) -> None:
        # Never breaks a send.
        with suppress(Exception):
            self._game_send_blocked().pop(chat_key, None)

    @staticmethod
    def _is_send_rights_error(error: str) -> bool:
        """True when a gateway error names a lost send right."""
        lowered = (error or "").lower()
        return any(m in lowered for m in
                   RuntimeGamesMixin._SEND_RIGHTS_MARKERS)

    def _game_send_failed(self, chat_key: str, error: str, *,
                          message: Any = None) -> None:
        """One shared handler for every failed game send. Never raises.

        The failure is always logged (the existing WARN line stays
        byte-identical, so box logs keep matching). A rights error
        additionally marks the chat send-blocked — the engine's
        turn clock stops for that chat — and pages the owner with
        the chat and the missing right named (the notifier dedupes
        repeats by subject). When the failed send was answering a
        typed message, its conversation claim is released, so the
        sender's re-type is a fresh turn instead of a duplicate
        the ledger holds as "already answered".
        """
        _log.warning("game send failed in %s: %s", chat_key, error)
        if message is not None:
            try:
                key = reply_content_key(message)
                ledger = self._shared_conversation_claims()  # type: ignore[attr-defined]
                if key and ledger is not None:
                    ledger.release(key)
            except Exception:  # noqa: BLE001 - never breaks a reply
                pass
        if not self._is_send_rights_error(error):
            return
        self._mark_send_blocked(chat_key, error)
        try:
            Notifier(self.context, self.gateway).publish(
                "game",
                title=f"❌ game reply could not be sent in {chat_key}",
                body=("Devon tried to send a game reply into this chat "
                      "and the platform refused it: "
                      f"{error}. The game there is paused — nobody is "
                      "stalled or forfeited while the bot cannot speak. "
                      "Give the bot the right to send messages in that "
                      "chat and the game resumes on the next move."),
                alert_subject=chat_key)
        except Exception:  # noqa: BLE001 - the page never breaks a game
            _log.debug("game send failure page failed for %s",
                       chat_key, exc_info=True)

    def _game_last_move(self, chat_key: str) -> dict[str, Any] | None:
        """The last routed move in this chat, delivery-tracked."""
        try:
            store = self.__dict__.get("_game_last_moves")
            if not isinstance(store, dict):
                return None
            rec = store.get(chat_key)
            return dict(rec) if isinstance(rec, dict) else None
        except Exception:  # noqa: BLE001 - never breaks a move
            return None

    def _game_store_last_move(self, chat_key: str, *, sender: str,
                              text: str, reply: str, room: Any) -> None:
        """Remember a routed move until its delivery is known."""
        try:
            store = self.__dict__.get("_game_last_moves")
            if not isinstance(store, dict):
                store = self.__dict__["_game_last_moves"] = {}
            store[chat_key] = {"sender": sender, "text": text,
                               "reply": reply, "room": room,
                               "delivered": None}
        except Exception:  # noqa: BLE001 - never breaks a move
            pass

    def _game_note_move_delivered(self, chat_key: str, ok: bool) -> None:
        """Record whether the last routed move's reply reached the
        chat. Only a pending record (delivered None) is updated — a
        note arriving after a newer move must not stamp the newer
        move."""
        try:
            store = self.__dict__.get("_game_last_moves")
            if not isinstance(store, dict):
                return
            rec = store.get(chat_key)
            if isinstance(rec, dict) and rec.get("delivered") is None:
                rec["delivered"] = bool(ok)
        except Exception:  # noqa: BLE001 - never breaks a move
            pass

    @staticmethod
    def _game_fold_move(text: str) -> str:
        """Fold a typed move for comparison: case + whitespace."""
        return " ".join(str(text or "").split()).casefold()

    def _game_send(self, chat_key: str, text: str) -> None:
        """Engine output → the same chat it came from, on any platform.

        Virtual relay rooms (``relay:<code>``) fan out to BOTH players'
        real chats — otherwise scheduler emissions (turn timeouts, idle
        expiry, finishes) would vanish into a chat key no platform
        owns. Game text is platform-shaped on the way out (A2):
        WhatsApp gets its markdown conversion, every other platform
        is untouched.
        """
        text = _game_text_for_platform(text, chat_key)
        if self._group_system_blocked(chat_key):
            # §33, unified (groupdup): the runtime's last mile
            # suppresses what the engine's own _emit gate missed
            # (a direct _game_send caller, a relay fan-out into a
            # blocked room) — nothing autonomous reaches a group
            # the bot systems must not play in.
            return
        if (chat_key or "").startswith("relay:"):
            try:
                relay = self._game_engine().relay
                room = relay.get_relay_for_virtual(chat_key)
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._game_send", e)
                room = None
            if room is not None:
                for other in (room.chat_a, room.chat_b):
                    self._relay_send(other, text)
                return
        ref = ChatRef.parse(chat_key)
        for chunk in self._game_chunks(text):
            try:
                result = self.gateway.send(ref.platform, ref, chunk)
                if not result.ok:
                    self._game_send_failed(chat_key, result.error or "")
                else:
                    self._clear_send_blocked(chat_key)
            except Exception:  # noqa: BLE001
                # Keep the traceback (the old behaviour) AND run the
                # shared handler, so an exception-shaped failure gets
                # the same rights detection / send-blocked marking.
                _log.exception("game send failed in %s", chat_key)
                self._game_send_failed(chat_key, "send raised")

    @staticmethod
    def _game_chunks(text: str, limit: int = 3800) -> list[str]:
        """Split long game reports at newlines for platform limits."""
        text = text or ""
        if not text:
            return []
        if len(text) <= limit:
            return [text]
        chunks: list[str] = []
        while len(text) > limit:
            cut = text.rfind("\n", 0, limit)
            if cut < limit // 2:
                cut = limit
            chunks.append(text[:cut])
            text = text[cut:].lstrip("\n")
        if text:
            chunks.append(text)
        return chunks

    def _game_player(self, message: Any) -> Any:
        from dataclasses import replace

        from ...games.players import (
            Player,
            canonical_whatsapp_sender_id,
            is_placeholder_name,
            sender_id_label,
        )

        sender_id = (getattr(message, "sender_id", "") or "").strip()
        wa_alias_key = ""
        if (getattr(message.chat, "platform", "") or "").lower() == "whatsapp":
            # One human, one game identity (register #29): the
            # bridge reports the sender's phone JID and LID as the
            # pair (sender_id, sender_alt_id) in either order,
            # depending on the account's addressing migration.
            # The phone form is canonical; folding happens HERE,
            # at resolution, so every game surface sees one player.
            meta = getattr(message, "meta", None)
            alt_id = ""
            if isinstance(meta, dict):
                alt_id = str(meta.get("sender_alt_id") or "").strip()
            orig_id = sender_id
            sender_id = canonical_whatsapp_sender_id(sender_id, alt_id)
            # The alias is whichever reported form is NOT the
            # canonical one — a profile minted under it is the
            # same human's record, folded into the canonical key
            # below, once the player exists.
            for cand in (orig_id, alt_id):
                if cand and cand != sender_id:
                    wa_alias_key = f"whatsapp:{cand}"
                    break
        sender = (getattr(message, "sender", "") or "").strip()
        if not sender:
            # Never a literal "unknown" player: a member whose
            # display name genuinely didn't arrive is labelled by
            # their id — an honest fact, not a placeholder. The
            # chat peer is the last resort (a DM's peer IS the
            # sender).
            sender = sender_id_label(sender_id)
            if not sender:
                peer = (getattr(message.chat, "peer", "") or "").strip()
                sender = sender_id_label(peer)
            if not sender:
                sender = sender_id_label(
                    (getattr(message.chat, "chat_id", "") or "").strip())
        username = (getattr(message, "sender_username", "") or "").strip()
        if sender_id:
            # Stable platform user id: one human, one game identity —
            # display-name changes and the telegram/telegram-bot endpoint
            # split can no longer fork profiles.  The display name rides
            # along as the label (name-authority rules in PlayerStore);
            # the Telegram username rides along for @mention lookup.
            player = Player.from_sender(message.chat.platform, sender_id,
                                        sender, username=username)
        else:
            # No numeric sender ID and NOT a DM: the sender is a channel/group
            # entity (or otherwise unresolvable). Never mint a name-keyed game
            # profile for it — that's how phantom rows like
            # `telegram:xauusd_sentinel_signal` were created. Callers already
            # handle player=None (see _control_game / _route_game_move).
            kind = getattr(getattr(message, "chat", None), "kind", "")
            if str(kind).lower() != ChatKind.DM:
                _log.debug(
                    "game: refusing name-keyed profile for non-DM sender %r "
                    "(kind=%s) — no sender_id",
                    sender, kind,
                )
                return None
            player = Player.from_sender(message.chat.platform, sender, sender,
                                        username=username)
        if wa_alias_key:
            try:
                self._game_engine().store.fold_alias_key(
                    player.key, wa_alias_key)
            except Exception as e:  # noqa: BLE001 - fold is recovery, not a gate
                record_failure(
                    "runtime_games.RuntimeGamesMixin._game_player_fold", e)
        # Canonical display name: the per-message sender label can be a
        # synthetic `user_<id>` placeholder when the sender entity was
        # unresolvable (e.g. group messages).  The stored profile holds
        # the real display name — prefer it so game text says "Mary",
        # not the placeholder.  Best-effort: without an engine backing
        # this mixin (unit tests), the per-message label stands.
        if is_placeholder_name(player.name):
            try:
                prof = self._game_engine().store.get_for(player)
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._game_player", e)
                prof = None
            if (prof is not None and prof.name
                    and not is_placeholder_name(prof.name)):
                player = replace(player, name=prof.name)
        return player

    @staticmethod
    def _game_player_for_key(chat_key: str) -> Any:
        """A stable player for console-style calls that only carry a key."""
        from ...games.players import Player, sender_id_label

        try:
            ref = ChatRef.parse(chat_key)
        except Exception as e:
            record_failure("runtime_games.RuntimeGamesMixin._game_player_for_key", e)
            ref = ChatRef(platform="local", chat_id="console")
        # The display label is the id's user part (a WhatsApp DM's
        # number), never the raw JID with its domain attached.
        label = sender_id_label(ref.chat_id) or ref.chat_id[:40]
        return Player.from_sender(ref.platform, ref.chat_id, label)

    def _game_player_for_command(self, message: Any,
                                 chat_key: str) -> Any:
        """The player for a handle_control game branch.

        A live inbound message carries its real sender — use it,
        so a group game seats the human who typed the command. A
        console call carries no message: the chat key is the
        player (the console path is DM by construction — every
        handle_control game branch defaults its kind to "dm" when
        there is no message). A group message whose sender is
        unresolvable yields None here — every game handler
        already refuses None honestly — instead of minting a
        profile for the chat itself. That minting is the
        group-as-player defect: a deferred group /game failed
        over through handle_control and seated
        `telegram:-1004381594376` as the arena's human.
        """
        if message is not None:
            return self._game_player(message)
        return self._game_player_for_key(chat_key)

    @staticmethod
    @staticmethod
    def _profile_line(prof: Any, display_name: str = "") -> str:
        items = ", ".join(f"{k}×{v}" for k, v in (prof.items or {}).items()) or "none"
        games = prof.games_played or 0
        pct = round(100 * prof.wins / games) if games else 0
        if prof.streak > 0:
            streak = f"win streak {prof.streak}"
        elif prof.streak < 0:
            streak = f"loss streak {-prof.streak}"
        else:
            streak = "no streak"
        # Prefer the live sender name (from the current message) over the
        # stored DB name, which can go stale after merges — this keeps
        # /game stats consistent with /inventory and /skill.
        from ...social.chat.design import name as _design_name
        from ...social.chat.design import number as _design_number
        name = (display_name or "").strip() or prof.name or prof.key
        return (f"📊 {_design_name(name)} — {_design_number(prof.wins)}W "
                f"{_design_number(prof.losses)}L "
                f"{_design_number(prof.draws)}D · "
                f"{_design_number(f'{pct}%')} · {streak}\n"
                f"   {_design_number(games)} games · "
                f"🪙 {_design_number(prof.coins)} · "
                f"{_design_number(prof.points)} points "
                f"· items: {items}")

    # ── arena ────────────────────────────────────────────────────────────────
    def _control_arena(self, tail: str, chat_key: str, *,
                       player: Any = None, kind: str = "dm") -> str:
        from ..arena import Arena
        from ..features import feature_enabled

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        # ── PvP verbs: duel challenges + raid boss ────────────────────
        # (the rest of this handler is the self-improvement arena)
        if verb == "challenge":
            if not feature_enabled(self.context, "games"):
                return "games are off. /features games on"
            who = parts[1] if len(parts) > 1 else ""
            if not who:
                return ("usage: /arena challenge @user — challenge "
                        "someone to a 1v1 duel. they accept with "
                        "/game accept <code> (or /arena accept <code>).")
            return self._challenge_player("pvp", who, chat_key, player)
        if verb == "raid":
            if not feature_enabled(self.context, "games"):
                return "games are off. /features games on"
            if player is None:
                return "raid needs a chat sender — run it where you play."
            engine = self._game_engine()
            try:
                room, msgs = engine.start(chat_key, "raid", player,
                                          kind=kind)
            except ValueError as exc:
                return str(exc)
            body = "\n".join(msgs) or engine.describe(room)
            text = f"🎮 {body}"
            return _actionable_or_text(
                text, _game_start_rows(body))
        if verb == "accept":
            if not feature_enabled(self.context, "games"):
                return "games are off. /features games on"
            if player is None:
                return ("accept needs a chat sender — paste the /arena "
                        "accept <code> in the chat where you play.")
            if len(parts) < 2:
                return "usage: /arena accept <invite_code>"
            code = parts[1]
            try:
                relay = self._game_relay()
                relay_room = relay.accept_invite(code, chat_key, player)
                self._relay_send(
                    relay_room.chat_a,
                    f"🎮 {player.name} accepted your "
                    f"{relay_room.game_name} invite — game on! play in "
                    f"your DM, moves are relayed.")
                return _actionable_or_text(
                    ("game started! play here in this chat — your moves "
                     "are relayed to your opponent."),
                    [[("🚪 Quit", "game quit")]])
            except ValueError as exc:
                return str(exc)
        # ── self-improvement arena below ──────────────────────────────
        # Reuse the runtime's arena (loop state lives per instance).
        arena = getattr(self, "_arena", None) or Arena(self.context)
        if verb == "stats":
            s = arena.stats()
            builds = ", ".join(f"{k}={v}" for k, v in s["builds"].items())
            last = time.strftime("%m-%d %H:%M", time.localtime(s["last_cycle"])) if s["last_cycle"] else "never"
            interval = arena.interval_hours()
            interval_txt = f"{interval:g}h" if interval else "config default"
            return (f"arena stats — cycles: {s['cycles']} · knowledge rows: {s['knowledge']} · "
                    f"builds: {builds or '0'}\n"
                    f"last cycle: {last} · loop interval: {interval_txt}")
        if verb == "digest":
            n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
            rows = arena.digests(n)
            if not rows:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    "no digests yet — run a cycle first.",
                    [[("🏟️ Run a cycle", "arena run")]],
                    session="arena", session_edit=True)
            lines = []
            for r in rows:
                when = time.strftime("%m-%d %H:%M", time.localtime(r.get("created_at", 0)))
                lines.append(f"── {when} · {r['topic']} ({r.get('category', '?')})\n{str(r.get('digest', ''))[:900]}")
            text = "\n\n".join(lines)
            if len(text) > 1800:
                chat = self._ref_from_key(chat_key)
                return self._send_long_checked(chat.platform, chat, text)
            return text
        if verb == "schedule":
            if len(parts) > 1 and parts[1].replace(".", "", 1).isdigit():
                hours = float(parts[1])
                if not arena.set_interval(hours):
                    return ("couldn't save the interval (the store refused the "
                            "write) — try again, or /arena status to check "
                            "the loop is alive")
                return f"loop interval set to {hours:g}h (live — the running loop picks it up next cycle)"
            live = arena.interval_hours()
            live_txt = f"{live:g}h" if live else "config default"
            return f"loop interval: {live_txt} — /arena schedule <hours> to change"
        if verb == "loop":
            mode = parts[1].lower() if len(parts) > 1 else "status"
            if mode == "on":
                if not feature_enabled(self.context, "arena"):
                    return "loop blocked: feature off — /features arena on first"
                from ..power import power_mode_for
                if not power_mode_for(self.context).active:
                    return "loop blocked: power mode is locked (the loop is a power-mode capability)"
                if arena.start_loop():
                    persistent = "" if getattr(self, "_arena", None) is arena else (
                        "\n(note: this session only — add NM_ARENA_ENABLED=1 to ~/.nomorals/.env "
                        "to auto-start it on every boot)"
                    )
                    live = arena.interval_hours()
                    live_txt = f"{live:g}h" if live else "config default"
                    return (f"background loop running — interval {live_txt}, "
                            f"it researches + digests on its own{persistent}")
                return "loop is already running"
            if mode == "off":
                arena.stop_loop()
                return "background loop stopped"
            state = "running" if arena.loop_running() else "idle"
            live = arena.interval_hours()
            live_txt = f"{live:g}h" if live else "config default"
            return f"loop: {state} (interval {live_txt})"
        if verb == "topic":
            sub = parts[1].lower() if len(parts) > 1 else "list"
            if sub == "add":
                text = " ".join(parts[2:]).strip()
                if not text:
                    return "usage: /arena topic add <topic>"
                return arena.add_topic(text)
            custom = arena.custom_topics()
            if not custom:
                return "topic bank is empty — /arena topic add <topic> to add one"
            return f"topic bank ({len(custom)}): " + " · ".join(custom[:15])
        if verb == "builds":
            rows = arena.all_builds(20)
            if not rows:
                return "no arena builds yet (power mode + /features arena on + arena.build config)"
            lines = ["arena builds:"]
            for r in rows:
                when = time.strftime("%m-%d %H:%M", time.localtime(r.get("created_at", 0)))
                lines.append(f"  {r['id']} [{r['status']}] {r.get('name', '?')} — {str(r.get('purpose', ''))[:60]} ({when})")
            return "\n".join(lines)
        if verb == "status":
            pending = arena.builds()
            stream = arena.stream(1)
            loop_running = arena.loop_running()
            loop = "loop: running" if loop_running else "loop: idle"
            lines = [f"arena — {loop}"]
            _arena_on = feature_enabled(self.context, "arena")
            lines.append(f"feature: {'on' if _arena_on else 'off'}")
            lines.append(f"knowledge rows: {self._arena_knowledge_count()}")
            # Idle ≠ dead: when the background loop isn't running, kick off
            # one research cycle on the laid-out path (topic bank first),
            # in the background, with a cooldown so status spam can't
            # stack cycles.
            if (not loop_running and feature_enabled(self.context, "arena")
                    and self._arena_idle_research_due(arena)):
                chat = self._ref_from_key(chat_key)
                lines.append("loop idle → researching the next topic now")
                self._arena_idle_research(arena, chat)
            if pending:
                lines.append("pending builds:")
                for row in pending[:5]:
                    lines.append(f"  {row['id']} — {row.get('name')} ({row.get('purpose', '')[:50]})")
            else:
                lines.append("pending builds: none")
            if stream:
                last = stream[0]
                lines.append(f"last event: {last['kind']} {str(last.get('payload', {}).get('topic', ''))[:50]}")
            from ...social.chat.tgbot_buttons import actionable

            return actionable(
                "\n".join(lines),
                [[("⏸️ Turn arena off", "features arena off")]
                 if _arena_on else
                 [("▶️ Turn arena on", "features arena on")]])
        if verb == "run":
            if not feature_enabled(self.context, "arena"):
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    "arena is off.",
                    [[("▶️ Turn arena on", "features arena on")]],
                    session="arena", session_edit=True)
            topic = " ".join(parts[1:]).strip() or None
            chat = self._ref_from_key(chat_key)

            def _notify(text: str) -> None:
                try:
                    self.gateway.send(chat.platform, chat, text)
                except Exception as e:
                    record_failure("runtime_games.RuntimeGamesMixin._notify", e)

            try:
                self.gateway.send(chat.platform, chat,
                                  f"⏳ arena cycle starting{': ' + topic[:60] if topic else ''}…")
            except Exception as _partner_exc:
                record_failure("runtime_games.RuntimeGamesMixin._control_arena", _partner_exc)
            result = arena.run_cycle(topic=topic, notify=_notify)
            if not result.get("ok"):
                return f"arena cycle failed: {result.get('error')}"
            build = result.get("build")
            build_line = (f"build {build['id']} sent for review." if build
                          else "no build this cycle (power mode + arena.build required).")
            return (f"arena cycle done: “{result['topic']}” — digested into knowledge "
                    f"in {result.get('seconds', 0)}s. {build_line}")
        if verb == "topics":
            from ..arena.topics import category_table, topics_table

            if tail and tail.strip().lower() not in {"", "all"}:
                return category_table(tail.strip().lower()[:40])
            try:
                profile = arena.interest_profile()
            except Exception as _partner_exc:
                record_failure("runtime_games.RuntimeGamesMixin._control_arena:2132", _partner_exc)
                profile = None
            return topics_table(profile=profile, db=self.context.db)
        if verb == "surprise":
            if not feature_enabled(self.context, "arena"):
                return "arena is off. /features arena on"
            seed = None
            if tail and tail.strip().lstrip("-").isdigit():
                seed = int(tail.strip())
            chat = self._ref_from_key(chat_key)

            def _notify2(text: str) -> None:
                try:
                    self.gateway.send(chat.platform, chat, text)
                except Exception as e:
                    record_failure("runtime_games.RuntimeGamesMixin._notify2", e)

            result = arena.run_cycle(notify=_notify2, surprise=True, seed=seed)
            if not result.get("ok"):
                return f"surprise cycle failed: {result.get('error')}"
            return (f"🎲 surprise cycle done: “{result['topic']}” "
                    f"[{result.get('category')}] — digested into knowledge "
                    f"in {result.get('seconds', 0)}s.")
        if verb == "stream":
            limit = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
            kind_filter = parts[1].lower() if len(parts) > 1 and not parts[1].isdigit() else None
            events = arena.stream(limit if not kind_filter else limit * 10)
            if kind_filter:
                events = [e for e in events if e.get("kind") == kind_filter][:limit]
            if not events:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    "arena stream is empty — run a cycle first.",
                    [[("🏟️ Run a cycle", "arena run")]],
                    session="arena", session_edit=True)
            lines = [f"arena stream (last {len(events)}):"]
            for ev in events:
                payload = ev.get("payload") or {}
                detail = (payload.get("topic") or payload.get("name")
                          or payload.get("error") or ev.get("kind", ""))
                when = time.strftime("%m-%d %H:%M", time.localtime(ev.get("ts", 0)))
                lines.append(f"  {when}  {ev.get('kind', '?'):<8} {str(detail)[:70]}")
            return "\n".join(lines)
        if verb == "export":
            limit = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 200
            text = arena.export(limit)
            if not text.strip():
                return "arena knowledge is empty — run some cycles first."
            try:
                path = self.context.settings.home_path / f"arena_export_{int(time.time())}.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text + "\n", "utf-8")
            except Exception as exc:  # noqa: BLE001
                return f"export failed: {exc}"
            return (f"exported {len(text.splitlines())} training rows → {path}\n"
                    "that's the live stream, in the export format — ready for the Colab training run.")
        if verb == "ship":
            from ..arena.ship import ship_queue

            try:
                queue = ship_queue(self.context.db, self.context)
            except Exception as exc:  # noqa: BLE001
                return f"ship queue failed: {exc}"
            if not queue:
                return ("ship queue is empty — promote a build first "
                        "(/arena promote <build-id>)")
            lines = ["arena ship queue:"]
            for q in queue:
                files = q["edits"]
                shown = ", ".join(files[:4])
                if len(files) > 4:
                    shown += f" (+{len(files) - 4} more)"
                lines.append(f"  {q['id']} [{q['status']}] "
                             f"{q['instruction'][:60]} :: {shown}")
            return "\n".join(lines)
        if verb == "promote":
            if len(parts) < 2:
                return "usage: /arena promote <build-id>"
            from ..arena.ship import promote_build
            from ..evolution import _REPO_ROOT, EvolutionAgent

            try:
                pid = promote_build(self.context.db, self.context, parts[1],
                                    _REPO_ROOT)
                prop = EvolutionAgent(self.context)._load(pid)
                files = [e["path"] for e in (prop.edits if prop else [])
                         if isinstance(e, dict)]
            except Exception as exc:  # noqa: BLE001
                return f"promote failed: {exc}"
            shown = ", ".join(files[:6])
            if len(files) > 6:
                shown += f" (+{len(files) - 6} more)"
            return (f"promoted build {parts[1]} → proposal {pid} "
                    f"({len(files)} files: {shown})\n"
                    f"verify with /arena apply {pid}")
        if verb == "apply":
            if len(parts) < 2:
                return "usage: /arena apply <proposal-id>"
            from ..arena.ship import approve_ship
            from ..evolution import _REPO_ROOT

            try:
                result = approve_ship(self.context.db, self.context, parts[1],
                                      _REPO_ROOT, commit=True, full_suite=False)
            except Exception as exc:  # noqa: BLE001
                return f"apply failed: {exc}"
            if result.get("applied"):
                files = ", ".join(result.get("edits", []))
                return (f"shipped {result['proposal']} → {files} "
                        f"(commit {result.get('commit', 'n/a')})")
            return (f"not applied: {result.get('reason', 'unknown')} — "
                    f"{str(result.get('report', ''))[:400]}")
        if verb == "reject":
            if len(parts) < 3:
                return "usage: /arena reject <proposal-id> <reason>"
            from ..arena.ship import deny_ship

            if deny_ship(self.context.db, self.context, parts[1],
                         " ".join(parts[2:])):
                return f"rejected {parts[1]}"
            return f"no proposal {parts[1]!r}"
        if verb == "scores":
            try:
                from ..arena import scoring
            except ImportError:
                return ("arena scoring isn't available — the arena_scores "
                        "table exists (migration 61) but no scoring module "
                        "could be imported; nothing to show")
            try:
                table = scoring.category_scores(self.context.db)
            except Exception as exc:  # noqa: BLE001
                return f"scores failed: {exc}"
            if not table:
                return ("no arena scores recorded yet — the scoring worker "
                        "logs to arena_scores after each build")
            lines = ["arena category scores:"]
            for cat in sorted(table):
                s = table[cat]
                avg = (f"{s['avg']:.2f}" if s.get("avg") is not None
                       else "n/a")
                lat = (f"{s['avg_latency']:.1f}s"
                       if s.get("avg_latency") is not None else "n/a")
                lines.append(f"  {cat:<16} runs={s['runs']:<4} avg={avg:<6} "
                             f"latency={lat}")
            return "\n".join(lines)
        if verb == "sample":
            from ..arena.sampling import sample_challenge

            try:
                profile = arena.interest_profile()
            except Exception as _partner_exc:
                record_failure("runtime_games.RuntimeGamesMixin._control_arena:2278", _partner_exc)
                profile = None
            # db=None: a dry run — sample_challenge never touches the
            # database then, so no anti-repeat state is written and the
            # topic bank stays untouched.
            cat, topic, entry = sample_challenge(db=None, profile=profile,
                                                 anti_repeat=0)
            return (f"arena sample (preview — nothing recorded):\n"
                    f"  category:   {cat}\n"
                    f"  difficulty: {entry.get('d', '?')}\n"
                    f"  kind:       {entry.get('kind', '?')}\n"
                    f"  topic:      {topic}\n"
                    f"  verify:     {str(entry.get('verify', ''))[:120]}")
        if verb in {"approve", "deny"}:
            if len(parts) < 2:
                return f"usage: /arena {verb} <build-id>"
            return arena.approve(parts[1]) if verb == "approve" else arena.deny(parts[1])
        # An unknown verb is a topic: /arena hacking == /arena run hacking.
        if (tail or "").strip():
            return self._control_arena(f"run {tail.strip()}", chat_key=chat_key)
        return ("usage: /arena [status|run [topic]|surprise [seed]|stats|digest [n]|schedule [h]|loop on|off|"
                "topic add <t>|builds|topics [category]|stream [kind|n]|export [n]|approve <id>|deny <id>|"
                "promote <build-id>|ship|apply <proposal-id>|reject <proposal-id> <reason>|scores|sample]")

    def _arena_knowledge_count(self) -> int:
        try:
            row = self.context.db.query_one("SELECT COUNT(*) AS n FROM arena_knowledge")
            return int(row.get("n", 0)) if row else 0
        except Exception as e:
            record_failure("runtime_games.RuntimeGamesMixin._arena_knowledge_count", e)
            return 0

    #: cooldown between idle-triggered research cycles (seconds)
    _ARENA_IDLE_COOLDOWN = 30 * 60

    def _arena_idle_research_due(self, arena) -> bool:
        """True when an idle-triggered cycle may fire (cooldown elapsed)."""
        import time
        last = getattr(self, "_arena_idle_last_mono", 0.0)
        return (time.monotonic() - last) >= self._ARENA_IDLE_COOLDOWN

    def _arena_idle_research(self, arena, chat) -> None:
        """Run one arena research cycle in background; notify on completion."""
        import threading
        import time

        def _notify(text: str) -> None:
            try:
                self.gateway.send(chat.platform, chat, text)
            except Exception as e:
                record_failure("runtime_games.RuntimeGamesMixin._notify:2326", e)

        def _bg():
            try:
                result = arena.run_cycle(notify=_notify)
            except Exception as exc:  # noqa: BLE001
                _notify(f"arena idle research failed: {exc}")
                return
            if result.get("ok"):
                _notify(f"🔬 arena researched: {result.get('topic', '?')[:80]} "
                        f"({result.get('pages_read', 0)} pages, "
                        f"{result.get('seconds', 0)}s)")
            else:
                _notify(f"arena idle research: {result.get('error', 'no result')}")

        self._arena_idle_last_mono = time.monotonic()
        threading.Thread(target=_bg, daemon=True,
                         name="arena-idle-research").start()

    # ── trial accounts ───────────────────────────────────────────────────────
    def _control_trial(self, tail: str, chat_key: str) -> str:
        from ..trial import TrialFlow

        flow = TrialFlow(self.context, gateway=getattr(self, "gateway", None))
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "list"
        if verb == "list":
            return flow.list()
        if verb == "start":
            if len(parts) < 2:
                return "usage: /trial start <platform>"
            return flow.start(" ".join(parts[1:]))
        if verb == "assist" or verb == "signup":
            # Wave 59 per-call owner words: force-new (additional
            # account, fresh persona), name-shape=realistic|
            # disposable, persona, name=First_Last, --yes.  Standing
            # defaults live in /account config.
            from ...social.chat.owner_config_command import parse_trial_assist_tail
            opts = parse_trial_assist_tail(parts[1:])
            if opts["error"]:
                return f"⛔ {opts['error']}"
            if not opts["platform"]:
                return ("usage: /trial assist <platform> [--yes] "
                        "[force-new] [persona] "
                        "[name-shape=realistic|disposable] "
                        "[name=First_Last]")
            return flow.assist(
                opts["platform"], chat_key=chat_key,
                auto_yes=opts["auto_yes"], name=opts["name"],
                name_shape=opts["name_shape"],
                use_persona=opts["use_persona"],
                force_new_account=opts["force_new_account"])
        if verb == "confirm":
            if len(parts) < 2:
                return "usage: /trial confirm <token>"
            return flow.confirm_signup(parts[1], chat_key=chat_key)
        if verb == "status":
            return flow.assist_status()
        if verb == "resume":
            if len(parts) < 2:
                return "usage: /trial resume <checkpoint-id>"
            return flow.resume(parts[1], chat_key=chat_key)
        if verb == "sms":
            rest = parts[1:]
            if rest and rest[0].lower() == "code":
                return flow.temp_sms_code_async(chat_key)
            country = rest[0] if rest else "us"
            return flow.temp_number(country)
        if verb == "inbox":
            if len(parts) < 2:
                return ("usage: /trial inbox <service>  "
                        "(e.g. /trial inbox email_mailtm)")
            return flow.disposable_inbox(parts[1])
        if verb == "save":
            if len(parts) < 4:
                return "usage: /trial save <platform> <login> <password>"
            platform, login = parts[1], parts[2]
            secret = " ".join(parts[3:])
            flow.save(platform, login, secret)
            try:
                sent = flow.deliver(platform, gateway=self.gateway, via=chat_key)
            except Exception as exc:  # noqa: BLE001
                sent = f"stored, but delivery failed: {exc}"
            return f"stored the {platform.lower()} trial account (encrypted, local only). {sent}"
        if verb == "send":
            if len(parts) < 2:
                return "usage: /trial send <platform>"
            return flow.deliver(parts[1], gateway=self.gateway, via=chat_key)
        if verb == "rm":
            if len(parts) < 2:
                return "usage: /trial rm <platform>"
            return flow.remove(parts[1])
        return ("usage: /trial [list|start <p>|assist <p> [--yes] [force-new] [persona] [name-shape=realistic|disposable]|signup <p>|confirm <token>|status|resume <id>|sms [country]|"
                "sms code|inbox <service>|save <p> <login> <pass>|send <p>|rm <p>]")

    # ── sports bet analyst: /bet (analysis only — never places bets) ─────────
    def _control_bet(self, tail: str, chat_key: str) -> str:
        """The ensemble-ML sports bet analyst.

        /bet analyze <home> vs <away> [h d a] [--league L]
        /bet analyze [league] [--top N]  — auto-fetch upcoming fixtures
        /bet bankroll [set <amount>]
        /bet backtest [n] [--seed S]
        /bet record <home> <away> <hg>-<ag> [--league L]
        """
        from ..sports_bet import (
            BetStore,
            Fixture,
            OddsSnapshot,
            backtest,
            render_analysis,
            render_backtest,
            synthetic_history,
        )

        store = BetStore()
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""

        def _usage() -> str:
            return (
                "/bet analyze <home> vs <away> [home_odds draw_odds away_odds] "
                "[--league L]\n"
                "/bet analyze [league] [--top N] — fetch upcoming fixtures "
                "from the majors & analyze the best ones\n"
                "/bet bankroll [set <amount>]  — the paper bankroll\n"
                "/bet backtest [n] [--seed S]  — walk-forward backtest on "
                "synthetic history\n"
                "/bet record <home> <away> <hg>-<ag> [--league L]  — feed a "
                "result back in\n"
                f"bankroll: {store.bankroll:.2f}")

        if verb in ("", "help"):
            return _usage()

        if verb == "bankroll":
            if rest.lower().startswith("set"):
                try:
                    amt = float(rest.split()[1])
                except (IndexError, ValueError):
                    return "usage: /bet bankroll set <amount>"
                store.bankroll = amt
                store.save()
                return f"bankroll set to {amt:.2f}"
            return f"paper bankroll: {store.bankroll:.2f}"

        if verb == "backtest":
            n = 400
            seed = 7
            toks = rest.split()
            i = 0
            while i < len(toks):
                t = toks[i]
                if t == "--seed" and i + 1 < len(toks):
                    try:
                        seed = int(toks[i + 1])
                    except ValueError as e:  # noqa: E103 - unparseable --seed keeps default 7
                        record_failure("runtime_games.RuntimeGamesMixin._control_bet", e)
                    i += 2
                    continue
                if t.startswith("--seed="):
                    try:
                        seed = int(t.split("=", 1)[1])
                    except ValueError as e:  # noqa: E103 - unparseable --seed keeps default 7
                        record_failure("runtime_games.RuntimeGamesMixin._control_bet:2473", e)
                elif t.isdigit():
                    n = int(t)
                i += 1
            entries = synthetic_history(n=n, seed=seed)
            r = backtest(entries, bankroll=store.bankroll, seed=seed)
            return render_backtest(r)

        if verb == "record":
            toks = rest.split()
            if len(toks) < 3:
                return "usage: /bet record <home> <away> <hg>-<ag> [--league L]"
            home, away = toks[0], toks[1]
            try:
                hg_s, ag_s = toks[2].split("-")
                hg, ag = int(hg_s), int(ag_s)
            except ValueError:
                return "usage: /bet record <home> <away> <hg>-<ag> [--league L]"
            league = "GEN"
            if "--league" in toks:
                try:
                    league = toks[toks.index("--league") + 1]
                except IndexError as e:  # noqa: E103 - missing --league value keeps default GEN
                    record_failure("runtime_games.RuntimeGamesMixin._control_bet:2496", e)
            store.record(Fixture(home=home, away=away, league=league,
                                 home_goals=hg, away_goals=ag))
            elo_h = store.analyst.elo.rating(home)
            elo_a = store.analyst.elo.rating(away)
            return (f"recorded: {home} {hg}-{ag} {away}  "
                    f"(elo {elo_h:.0f} / {elo_a:.0f})")

        if verb == "analyze":
            from ..sports_bet import fixture_digest
            toks = rest.split()
            league_raw, toks = _pop_opt(toks, "--league")
            top_raw, toks = _pop_opt(toks, "--top", "--n")
            league = league_raw or "GEN"
            try:
                top_n = max(1, min(10, int(top_raw))) if top_raw else 3
            except (TypeError, ValueError):
                top_n = 3
            rest = " ".join(toks)
            import re as _re
            m = _re.split(r"\s+vs\.?\s+", rest, maxsplit=1, flags=_re.I)
            if len(m) < 2:
                # fixture mode: no "<home> vs <away>" given
                text = rest.strip()
                if text:
                    # maybe a bare league alias, e.g. "/bet analyze epl"
                    from ..sports_bet import EspnFetcher
                    if not EspnFetcher.resolve_league(text):
                        return ("usage: /bet analyze <home> vs <away> "
                                "[home_odds draw_odds away_odds]\n"
                                "   or: /bet analyze [league] [--top N] "
                                "(fetches upcoming fixtures)")
                    league = text
                return fixture_digest(store, league_text=league, top_n=top_n)
            home = m[0].strip()
            tail2 = m[1].strip().split()
            away_parts: list = []
            odds: list = []
            for t in tail2:
                try:
                    odds.append(float(t))
                except ValueError:
                    if odds:
                        break  # odds started, team name done
                    away_parts.append(t)
                if len(odds) == 3:
                    break
            away = " ".join(away_parts).strip()
            if not home or not away:
                return ("usage: /bet analyze <home> vs <away> "
                        "[home_odds draw_odds away_odds]")
            snaps = []
            if len(odds) == 3:
                snaps = [OddsSnapshot(bookmaker="chat", home=odds[0],
                                      draw=odds[1], away=odds[2])]
            elif odds:
                return "give all three odds (home draw away) or none"
            a = store.analyst.analyze(
                home, away, league=league, odds=snaps,
                fixtures=store.fixtures())
            return render_analysis(a)

        return f"unknown /bet verb {verb!r}\n{_usage()}"

    # ── betting desk: /desk (crash lab + timed signal calls) ────────────
    def _control_desk(self, tail: str, chat_key: str) -> str:
        """/desk — the betting desk (analysis only, never places bets).

        /desk status     — rounds, verdicts, signal calibration, keys
        /desk study      — one full cycle: collect, import, lab, sports
        /desk signals    — evaluate + publish callable timed calls
        /desk library    — per-game study records with evidence
        /desk collect    — fetch providers + import inbox + sports feeds
        /desk sources    — the desk's sources on the shared registry
        /desk provision [service] — key state, or drive provisioning

        Golden Swing (trading) is NOT this desk — it lives at /trade
        (and /markets for analysis). The bare card says so, and the
        trading verbs route there instead of stranding the user here
        (Focus 6, the /desk name collision).
        """
        from ..betdesk import BettingDesk, render_collect, render_library, render_status

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""

        # Golden Swing disambiguation (Focus 6): /desk is the betting
        # desk, but the name collides with Golden Swing's trading desk.
        # The bare/help card names both desks, and trading verbs land
        # on the trading desk (/trade) instead of stranding the user
        # here. Betting verbs keep their existing meaning — /desk
        # status is still the betting desk's status, /desk signals
        # still its signal calls; trading's are /trade status and
        # /markets signals. The routed verbs are the ones no betting
        # verb shares, so no betting user loses a verb.
        _DESK_DISAMBIGUATION = (
            "two desks live here — this one is the betting desk:\n"
            "  /desk … — betting desk (crash games, analysis only, "
            "never places bets)\n"
            "  /trade … — Golden Swing, the trading desk (demo/paper "
            "by default; live is gated)\n"
            "  /markets … — markets desk (BTC/stocks analysis, never "
            "trades)\n"
            "  /desk trade … — the trading desk, from here")
        _TRADE_VERBS = frozenset({
            # explicit alias: /desk trade [rest] == /trade [rest]
            "trade", "trading", "golden", "goldenswing",
            # unambiguous /trade verbs (Focus 1–5 surface)
            "positions", "open", "close", "stats", "heat", "kelly",
            "size", "mode", "live", "demo", "supervision", "policy",
            "analyze", "backtest", "signal", "indicators", "risk",
            "lessons", "meta", "evidence",
        })
        if verb in _TRADE_VERBS:
            from ...finance.commands import control_trade

            routed = rest if verb in (
                "trade", "trading", "golden", "goldenswing") else (tail or "")
            return control_trade(
                routed, context=getattr(self, "context", None))

        try:
            vault = self._provision_vault()
        except Exception as e:
            record_failure("runtime_games.RuntimeGamesMixin._control_desk", e)
            vault = None  # status to env-only key state, never a crash
        desk = BettingDesk(getattr(self, "context", None), vault=vault)

        def _usage() -> str:
            return ("/desk status — rounds, verdicts, signal calibration, "
                    "source + key state\n"
                    "/desk study — run one full desk cycle now\n"
                    "/desk signals — publish callable signal calls "
                    "(>= 2m lead, lab-confirmed time structure only)\n"
                    "/desk library — per-game verdicts with evidence\n"
                    "/desk collect — fetch providers + import inbox + "
                    "sports feeds\n"
                    "/desk sources — betting sources on the registry\n"
                    "/desk provision [service] — key state, or drive "
                    "provisioning for odds-api / football-data\n"
                    "analysis only — the desk never places bets")

        if verb in ("", "help"):
            return _DESK_DISAMBIGUATION + "\n" + _usage()
        if verb == "status":
            return render_status(desk.status())
        if verb == "library":
            return render_library(desk.library())
        if verb == "collect":
            return render_collect(desk.collect())
        if verb == "study":
            rep = desk.study(deliver_signals=False)
            lines = ["desk study cycle:"]
            for key, v in (rep.get("verdicts") or {}).items():
                lines.append(f"  {key}: {v.get('verdict')} "
                             f"({v.get('n_rounds', 0)} rounds)")
            sc = rep.get("sports_collect") or {}
            if sc.get("error"):
                lines.append(f"  sports collect: {sc['error']}")
            else:
                lines.append(f"  sports collect: {sc.get('landed', 0)} "
                             f"new fixtures landed")
            sports = rep.get("sports") or {}
            lines.append(f"  sports scan: "
                         f"{'ok' if sports.get('ok') else sports.get('detail', 'failed')}")
            return "\n".join(lines)
        if verb == "signals":
            desk.analyze_all()
            rep = desk.run_signals(deliver=True)
            if rep["published"]:
                lines = [f"published {len(rep['published'])} signal "
                         f"call(s):"]
                for pub in rep["published"]:
                    c = pub["call"]
                    lines.append(
                        f"  {c['provider']}/{c['game']} target "
                        f"{c['target']:.2f}x, lead "
                        f"{(c['window_start'] - c['published_at']) / 60:.0f}m"
                        f" — {pub.get('detail', '')}")
                return "\n".join(lines)
            return ("no callable signals right now:\n" +
                    "\n".join(f"  {r}" for r in rep["no_call_reasons"]))
        if verb == "sources":
            from ..betdesk.sources import betting_status
            st = betting_status(desk.registry)
            if not st["sources"]:
                return "no betting sources registered yet"
            return "\n".join(
                f"{s['domain']} — {s['health']} ({s['origin']})"
                for s in st["sources"])
        if verb == "provision":
            from ..betdesk.sources import ensure_provisioning
            ids = ensure_provisioning()
            arg = parts[1].strip() if len(parts) > 1 else ""
            if arg:
                from ...accounts.provisioning import (
                    get_provision_bundle,
                    get_provision_service,
                )
                bundle = get_provision_bundle(arg)
                if bundle and all(s.id in ids for s in bundle):
                    # The bundle word ("desk" itself): drive each
                    # desk service in turn, per-service outcomes —
                    # the same behaviour as /provision desk.
                    sections = []
                    for svc in bundle:
                        sections.append(f"── {svc.display} ──")
                        sections.append(self._run_provision_drive(
                            svc.id, chat_key=chat_key))
                    return "\n".join(sections)
                svc = get_provision_service(arg)
                if svc is None or svc.id not in ids:
                    return (f"{arg!r} is not a desk API service — the "
                            f"desk provisions: {', '.join(ids)}")
                # The real drive, through the same mixin /provision
                # uses: signup/login on the owner's own account,
                # page flow, live validation, vault, env bridge.
                return self._run_provision_drive(svc.id,
                                                 chat_key=chat_key)
            lines = ["desk API services in self-provisioning: "
                     + ", ".join(ids)]
            for p in desk.status()["provisioning"]:
                if not p["key_present"]:
                    state = "MISSING"
                elif p.get("source") == "vault":
                    state = ("present — vaulted"
                             + (f", validated: {p['validation']}"
                                if p.get("validation") else ""))
                else:
                    state = "present"
                lines.append(f"  {p['service']} ({p['env_key']}): {state}")
            lines.append("drive one with /desk provision <service> "
                         "(owner's own account; the key is validated "
                         "live, then vaulted)")
            return "\n".join(lines)
        return (f"unknown /desk verb {verb!r}\n{_usage()}\n\n"
                "trading? Golden Swing lives at /trade — or /desk trade …")

    # ── markets desk: /markets (BTC/stocks lab + timed signal calls) ─
    def _control_markets(self, tail: str, chat_key: str) -> str:
        """/markets — the markets desk (analysis only, never trades).

        /markets status   — bars, verdicts, signal calibration, feeds
        /markets study    — one full cycle: collect, lab, library
        /markets signals  — evaluate + publish callable timed calls
        /markets library  — per-symbol study records with evidence
        /markets collect  — fetch daily + hourly bars per symbol
        /markets sources  — the desk's sources on the shared registry
        """
        from ..marketdesk import MarketsDesk, render_collect, render_library, render_status

        desk = MarketsDesk(getattr(self, "context", None))
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""

        def _usage() -> str:
            return ("/markets status — bars, verdicts, signal calibration, "
                    "feed + key state\n"
                    "/markets study — run one full desk cycle now\n"
                    "/markets signals — publish callable signal calls "
                    "(>= 2m lead, lab-confirmed hour structure only)\n"
                    "/markets library — per-symbol verdicts with evidence\n"
                    "/markets collect — fetch daily + hourly bars\n"
                    "/markets sources — market sources on the registry\n"
                    "analysis only — the desk never trades")

        if verb in ("", "help"):
            return _usage()
        if verb == "status":
            return render_status(desk.status())
        if verb == "library":
            return render_library(desk.library())
        if verb == "collect":
            return render_collect(desk.collect())
        if verb == "study":
            rep = desk.study(deliver_signals=False)
            lines = ["markets study cycle:"]
            for symbol, v in (rep.get("verdicts") or {}).items():
                lines.append(f"  {symbol}: {v.get('verdict')} "
                             f"({v.get('n_daily', 0)} daily, "
                             f"{v.get('n_hourly', 0)} hourly bars)")
            coll = rep.get("collect") or {}
            lines.append(f"  collect: +{coll.get('added', 0)} bars")
            for symbol, s in sorted((coll.get("symbols") or {}).items()):
                if not s.get("ok"):
                    lines.append(f"  {symbol} collect: {s.get('error', '')}")
            return "\n".join(lines)
        if verb == "signals":
            desk.analyze_all()
            rep = desk.run_signals(deliver=True)
            if rep["published"]:
                lines = [f"published {len(rep['published'])} signal "
                         f"call(s):"]
                for pub in rep["published"]:
                    c = pub["call"]
                    lines.append(
                        f"  {c['symbol']} window "
                        f"{(c['window_start'] - c['published_at']) / 60:.0f}m "
                        f"lead — {pub.get('detail', '')}")
                return "\n".join(lines)
            return ("no callable signals right now:\n" +
                    "\n".join(f"  {r}" for r in rep["no_call_reasons"]))
        if verb == "sources":
            from ..marketdesk.sources import keyed_feed_state, market_status
            st = market_status(desk.registry)
            lines = []
            for s in st["sources"]:
                lines.append(f"{s['domain']} — {s['health']} ({s['origin']})")
            for f in keyed_feed_state():
                lines.append(f"key {f['env_key']}: "
                             f"{'present' if f['key_present'] else f['status']}")
            return "\n".join(lines) if lines else "no market sources yet"
        return f"unknown /markets verb {verb!r}\n{_usage()}"

    # ── Pattern study: /pattern ────────────────────────────────────
    def _control_pattern(self, tail: str, chat_key: str) -> str:
        """/pattern — study plain-words market patterns, watch them live.

        /pattern study <rule> — parse the rule, backtest it against real
            history, store it (e.g. /pattern study Friday high <
            Thursday high => Monday low <= Friday low for XAUUSD)
        /pattern list         — every studied pattern + its score
        /pattern watch <id>   — arm a pattern's live watch
        /pattern unwatch <id> — disarm it
        /pattern check        — one live-watch sweep now
        /pattern status [id]  — one pattern's score, refreshed
        /pattern remove <id>  — forget a studied pattern
        """
        from ..marketdesk.patterns import (
            RULE_SYNTAX,
            check_watches,
            list_patterns,
            pattern_status,
            remove_pattern,
            render_check,
            render_pattern_list,
            render_status,
            render_study,
            set_watching,
            study_rule,
        )

        settings = getattr(getattr(self, "context", None),
                           "settings", None)
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""

        def _usage() -> str:
            return ("/pattern study <rule> — study a plain-words pattern "
                    "against real history\n"
                    "/pattern list — studied patterns + scores\n"
                    "/pattern watch <id> | unwatch <id> — arm/disarm the "
                    "live watch\n"
                    "/pattern check — one live-watch sweep now\n"
                    "/pattern status [id] — one pattern's score, refreshed\n"
                    "/pattern remove <id> — forget a studied pattern\n"
                    "rule syntax: Friday high < Thursday high => Monday "
                    "low <= Friday low for XAUUSD")

        if verb in ("", "help"):
            return _usage()
        if verb == "study":
            if not rest:
                return "study needs a rule — " + RULE_SYNTAX
            return render_study(study_rule(rest, settings=settings))
        if verb == "list":
            return render_pattern_list(list_patterns(settings=settings))
        if verb in ("watch", "unwatch"):
            if not rest:
                return f"{verb} needs a pattern id — see /pattern list"
            out = set_watching(rest.split()[0], verb == "watch",
                               settings=settings)
            if not out.get("ok"):
                return f"pattern {verb} failed: {out.get('error')}"
            p = out["pattern"]
            return (f"pattern {p['id']} — watching "
                    f"{'on' if p['watching'] else 'off'} ({p['name']})")
        if verb == "check":
            return render_check(check_watches(settings=settings))
        if verb == "status":
            if not rest:
                return render_pattern_list(list_patterns(settings=settings))
            return render_status(pattern_status(
                rest.split()[0], settings=settings))
        if verb == "remove":
            if not rest:
                return "remove needs a pattern id — see /pattern list"
            out = remove_pattern(rest.split()[0], settings=settings)
            if not out.get("ok"):
                return f"pattern remove failed: {out.get('error')}"
            return f"forgot pattern {out['removed']}"
        return f"unknown /pattern verb {verb!r}\n{_usage()}"

    # ── ApkForge: /apk (A1 dissect + A2 workbench) ─────────────────
    def _control_apk(self, tail: str, chat_key: str = "") -> str:
        """/apk — ApkForge, the APK workbench.

        /apk add <path-or-url>   — land an APK/bundle with provenance
        /apk list                — landed projects
        /apk status              — toolchain matrix + counts
        /apk show <project>      — one project's card
        /apk dissect <project>   — full static dissection -> dossier
        /apk teach <project> [topic] — a lesson from the dossier
        /apk diff <a> <b>        — component-wise diff of two versions
        /apk toolchain [provision] — Java toolchain state / provision
        /apk decode <project>    — apktool-decode the original
        /apk edit <project> manifest <field> <value> — label |
                      version_name | version_code | min_sdk |
                      target_sdk | debuggable | allow_backup
        /apk edit <project> permission add|remove <permission>
        /apk edit <project> strings <name> <value>
        /apk patch <project> <patch-json> — fail-closed patch
        /apk edits <project>     — the edit journal
        /apk undo <project> [edit#] — revert an edit (snapshot-exact)
        /apk build <project> [key-alias] — rebuild + zipalign +
                      vault-key sign + verify (build card)
        /apk keys                — vault keystores (fingerprints)
        /apk splits <project> [list|extract <part>|merge|
                      installset|generate]
        /apk jadx <project>      — decompile to Java (reading only)
        /apk bisect <p1,p2,…> <predicate> — the version where a
                      dossier property flipped (git-bisect contract)
        /apk signatures [promote|demote <prefix>] — tracker-table
                      growth: census, proposals, journaled promotion
        /apk hexpatch <project> <patch-json> — native .so byte patch
        /apk artifacts           — Museum census (sendable cards)
        /apk send <artifact> <platform> <chat> — deliver an artifact
        /apk buildsrc <dir|zip|git-url> [manual|gradle] — build an
                      app from a source project (route auto-detected)
        /apk new <name> [package] — scaffold a real buildable app
        /apk read <project> <path> — read a text file (smali above
                      all) from the decoded tree
        """
        from ..apkforge import (
            ApkForge,
            render_diff_card,
            render_dossier_card,
            render_list,
            render_project,
            render_status,
            render_toolchain,
        )

        forge = ApkForge(getattr(self, "context", None))
        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else ""

        def _usage() -> str:
            return ("\n".join([
                "/apk add <path-or-url> — land an APK or bundle "
                "with provenance",
                "/apk list — landed projects",
                "/apk status — toolchain matrix + counts",
                "/apk show <project> — one project's card",
                "/apk dissect <project> — full static dissection "
                "-> dossier",
                "/apk teach <project> [topic] — a lesson from the "
                "dossier (overview|manifest|permissions|components|"
                "certificate|build|code)",
                "/apk diff <a> <b> — component-wise diff",
                "/apk toolchain [provision] — Java toolchain",
                "/apk decode <project> — apktool decode",
                "/apk edit <project> manifest <field> <value>",
                "/apk edit <project> permission add|remove <perm>",
                "/apk edit <project> strings <name> <value>",
                "/apk patch <project> <patch-json>",
                "/apk edits <project> · /apk undo <project> [#]",
                "/apk build <project> [alias] — rebuild+sign+verify",
                "/apk keys — vault keystores",
                "/apk splits <project> [op] — bundle surgery",
                "/apk jadx <project> — Java reading surface",
                "/apk bisect <p1,p2,…> <predicate> — version where "
                "a property flipped, e.g. permission: "
                "android.permission.CAMERA",
                "/apk signatures [promote|demote <prefix>] — "
                "tracker table growth",
                "/apk hexpatch <project> <patch-json> — native .so "
                "byte patch",
                "/apk artifacts — Museum census",
                "/apk send <artifact> <platform> <chat> — deliver "
                "an artifact file",
                "/apk buildsrc <dir|zip|git-url> [manual|gradle] — "
                "build an app from source",
                "/apk new <name> [package] — scaffold a buildable "
                "app project",
                "/apk read <project> <path> — read a decoded text "
                "file (smali above all)",
            ]))

        if verb in ("", "help"):
            return _usage()
        if verb == "status":
            return render_status(forge.status())
        if verb == "list":
            return render_list(forge.list_projects())
        if verb == "add":
            if len(parts) < 2:
                return "usage: /apk add <path-or-url>"
            res = forge.add(parts[1])
            if res.get("error"):
                return res["error"]
            return render_project(res["project"])
        if verb == "show":
            if len(parts) < 2:
                return "usage: /apk show <project>"
            proj = forge.resolve(parts[1])
            if proj is None:
                return f"no project matches {parts[1]!r} — /apk list"
            return render_project(proj.card())
        if verb == "dissect":
            if len(parts) < 2:
                return "usage: /apk dissect <project>"
            res = forge.dissect(parts[1])
            if res.get("error"):
                return res["error"]
            return (render_dossier_card(res["dossier"])
                    + f"\n\nfull dossier: {res['dossier_path']}")
        if verb == "teach":
            if len(parts) < 2:
                return "usage: /apk teach <project> [topic]"
            res = forge.teach(parts[1],
                              parts[2] if len(parts) > 2 else "overview")
            if res.get("error"):
                return res["error"]
            return res["text"]
        if verb == "diff":
            if len(parts) < 3:
                return "usage: /apk diff <project> <other>"
            res = forge.diff(parts[1], parts[2])
            if res.get("error"):
                return res["error"]
            return (render_diff_card(res["diff"])
                    + f"\n\nfull report: {res['report_path']}")
        if verb == "toolchain":
            if len(parts) > 1 and parts[1] == "provision":
                res = forge.toolchain_provision()
                if res.get("error"):
                    return res["error"]
                return ("toolchain provisioned: "
                        f"new={res['provisioned_now']} "
                        f"present={res['already_present']} "
                        f"smoke={res['smoke_apktool_build']}")
            return render_toolchain(forge.toolchain_status())
        if verb == "decode":
            if len(parts) < 2:
                return "usage: /apk decode <project>"
            res = forge.decode(parts[1])
            if res.get("error"):
                return res["error"]
            return f"decoded → {res['decoded']}"
        if verb == "edit":
            if len(parts) < 4:
                return ("usage: /apk edit <project> manifest "
                        "<field> <value> | permission add|remove "
                        "<perm> | strings <name> <value>")
            proj_ref, kind = parts[1], parts[2].lower()
            rest = parts[3:]
            if kind == "manifest":
                if len(rest) < 2:
                    return "usage: /apk edit <p> manifest <field> <value>"
                field, value = rest[0], " ".join(rest[1:])
                kw = {field: value}
                if field in ("debuggable", "allow_backup"):
                    kw[field] = value.lower() in ("true", "1", "yes")
                res = forge.edit(proj_ref, "manifest", **kw)
            elif kind == "permission":
                if len(rest) < 2:
                    return ("usage: /apk edit <p> permission "
                            "add|remove <permission>")
                key = ("add_permission" if rest[0] == "add"
                       else "remove_permission")
                res = forge.edit(proj_ref, "manifest",
                                 **{key: rest[1]})
            elif kind == "strings":
                if len(rest) < 2:
                    return ("usage: /apk edit <p> strings <name> "
                            "<value>")
                res = forge.edit(proj_ref, "strings", name=rest[0],
                                 value=" ".join(rest[1:]))
            else:
                return f"unknown edit kind {kind!r} — manifest|permission|strings"
            if res.get("error"):
                return res["error"]
            ed = res["edit"]
            return (f"edit #{ed['edit_id']} applied: {ed['detail']} "
                    f"(snapshot {ed['snapshot']}) — undo with "
                    f"/apk undo {proj_ref} {ed['edit_id']}")
        if verb == "patch":
            chunks = (tail or "").strip().split(None, 2)
            if len(chunks) < 3:
                return "usage: /apk patch <project> <patch-json>"
            res = forge.patch(chunks[1], chunks[2])
            if res.get("error"):
                return res["error"]
            pr = res["patch_result"]
            return (f"patch {pr['patch']!r} applied as edit "
                    f"#{pr['edit_id']}: {pr['detail']}")
        if verb == "edits":
            if len(parts) < 2:
                return "usage: /apk edits <project>"
            res = forge.edits(parts[1])
            if res.get("error"):
                return res["error"]
            if not res["edits"]:
                return "no edits yet on this project"
            return "\n".join(
                f"  #{e['edit_id']} {e['op']}: {e.get('detail', '')}"
                + (" (undone)" if e["undone"] else "")
                for e in res["edits"])
        if verb == "undo":
            if len(parts) < 2:
                return "usage: /apk undo <project> [edit#]"
            res = forge.undo(parts[1],
                             int(parts[2]) if len(parts) > 2
                             and parts[2].isdigit() else None)
            if res.get("error"):
                return res["error"]
            return (f"edit #{res['undo']['undone_edit_id']} reverted "
                    "— pre-edit bytes restored from snapshot")
        if verb == "build":
            if len(parts) < 2:
                return "usage: /apk build <project> [key-alias]"
            res = forge.build(parts[1],
                              alias=parts[2] if len(parts) > 2 else "")
            if res.get("error"):
                return res["error"]
            return res["card_text"]
        if verb == "keys":
            res = forge.keys()
            if res.get("error"):
                return res["error"]
            if not res["keystores"]:
                return ("no ApkForge keystores in the vault yet — "
                        "the class key is generated + vaulted on "
                        "first build")
            return "\n".join(
                f"  {k['alias']}: cert {k['cert_sha256'][:24]}…"
                + (" (DEBUG)" if k["debug"] else "")
                for k in res["keystores"])
        if verb == "splits":
            if len(parts) < 2:
                return "usage: /apk splits <project> [op]"
            op = parts[2].lower() if len(parts) > 2 else "list"
            kw = {}
            if op == "extract" and len(parts) > 3:
                kw["part"] = parts[3]
            res = forge.splits(parts[1], op, **kw)
            if res.get("error"):
                return res["error"]
            if op == "list":
                rows = res["parts"]
                if not rows:
                    return "this project has no bundle parts"
                return "\n".join(
                    f"  {p['name']} — {p.get('size', 0):,} bytes · "
                    f"{p.get('package') or '—'}"
                    for p in rows)
            return str({k: v for k, v in res.items()
                        if k != "project"})
        if verb == "jadx":
            if len(parts) < 2:
                return "usage: /apk jadx <project>"
            res = forge.jadx(parts[1])
            if res.get("error"):
                return res["error"]
            return (f"jadx decompile → {res['jadx']} "
                    f"({res.get('java_files', 'cached')} java "
                    "files; reading surface only — edits happen "
                    "in the apktool project)")
        if verb == "bisect":
            chunks = (tail or "").strip().split(None, 2)
            if len(chunks) < 3:
                return ("usage: /apk bisect <p1,p2,…> <predicate> — "
                        "e.g. /apk bisect apk_a,apk_b,apk_c "
                        "permission: android.permission.CAMERA")
            res = forge.bisect(chunks[1], chunks[2])
            if res.get("error"):
                return res["error"]
            out = res["card_text"]
            if res.get("diff_path"):
                out += f"\n\ntransition diff: {res['diff_path']}"
            return out
        if verb == "signatures":
            op = parts[1].lower() if len(parts) > 1 else "list"
            kw = {}
            if op in ("promote", "demote"):
                if len(parts) < 3:
                    return f"usage: /apk signatures {op} <prefix>"
                kw["prefix"] = parts[2]
                if op == "demote" and len(parts) > 3:
                    kw["reason"] = " ".join(parts[3:])
            res = forge.signatures(op, **kw)
            if res.get("error"):
                return res["error"]
            if "card_text" in res:
                return res["card_text"]
            if "promoted" in res:
                e = res["promoted"]
                return (f"promoted {e['prefix']} — {e['label']} "
                        f"({e['kind']}); journaled with its "
                        f"evidence ({e['provenance']['occurrences']} "
                        "dossier(s))")
            if "demoted" in res:
                return f"demoted {res['demoted']['prefix']} — journaled"
            return str(res.get("proposals"))
        if verb == "hexpatch":
            chunks = (tail or "").strip().split(None, 2)
            if len(chunks) < 3:
                return "usage: /apk hexpatch <project> <patch-json>"
            res = forge.hexpatch(chunks[1], chunks[2])
            if res.get("error"):
                return res["error"]
            hr = res["hexpatch_result"]
            return (f"hex patch {hr['patch']!r} applied as edit "
                    f"#{hr['edit_id']}: {hr['detail']} — rebuild "
                    f"with /apk build {chunks[1]}")
        if verb == "artifacts":
            res = forge.artifacts()
            return res["card_text"]
        if verb == "send":
            if len(parts) < 4:
                return ("usage: /apk send <artifact> <platform> "
                        "<chat_id> — /apk artifacts lists ids")
            res = forge.send_artifact(parts[1], parts[2], parts[3])
            if res.get("error"):
                return res["error"]
            return (f"sent {res['artifact']['title']} → "
                    f"{res['sent']['platform']}:{res['sent']['chat_id']}")
        if verb == "buildsrc":
            if len(parts) < 2:
                return ("usage: /apk buildsrc <dir|zip|git-url> "
                        "[manual|gradle]")
            route = parts[2] if len(parts) > 2 and parts[2] in (
                "manual", "gradle") else ""
            res = forge.buildsrc(parts[1], route=route)
            if res.get("error"):
                return res["error"]
            return res["card_text"]
        if verb == "new":
            if len(parts) < 2:
                return "usage: /apk new <name> [package]"
            res = forge.new_project(
                parts[1], package=parts[2] if len(parts) > 2 else "")
            if res.get("error"):
                return res["error"]
            return res["card_text"]
        if verb == "read":
            if len(parts) < 3:
                return "usage: /apk read <project> <decoded-path>"
            res = forge.read_text(parts[1], parts[2])
            if res.get("error"):
                return res["error"]
            return res["file"]["text"]
        return f"unknown /apk verb {verb!r}\n{_usage()}"

    # ── pump desk: /pump (pump.fun intelligence, signals only) ────────
    def _control_re(self, tail: str, chat_key: str = "") -> str:
        """/re — the reverse-engineering organ (Pass 1).

        /re status               — engine matrix + store counts
        /re inspect <path>       — static-inspect one file (binary,
                                   firmware image or capture —
                                   routed by content): Evidence
                                   chain + residual unknowns,
                                   journaled to decisions + memory,
                                   routed to the deepest rung that
                                   can answer (Ghidra / light / spine
                                   / unblob / traffic readers)
        /re provision            — self-provision the deep rungs
                                   (pinned JDK + Ghidra + unblob +
                                   Frida; GDB via apt) and report
        /re dynamic <path> [frida|gdb]
                                 — run one target under the dynamic
                                   rung (Frida trace or GDB session):
                                   a copy in a per-run workdir
                                   under the namespace sandbox,
                                   network dropped; the run folds
                                   into Evidence with the rung named
        /re graph <path> [q t]   — Android reference graph over an
                                   APK or jadx tree: census, or
                                   callers|callees|class|search
        /re evidence [id]        — recent evidence, or one record
                                   with its provenance chain
        /re unknowns             — the open residual unknowns
        /re close <id> [observed|derived|inferred] <resolution>
                                 — close an unknown; the stated
                                   confidence pairs with authority
                                   shipped-artifact (observed/derived)
                                   or analyst-inference (inferred),
                                   and the store refuses a close
                                   weaker than the unknown requires
        /re audit                — the unknowns audit
        /re mission <question> -- <target> [target…]
                                 — Pass 4: plan + work a mission
                                   over the rungs; closes with a
                                   verified reconstruction per
                                   target. A question only running
                                   the target could answer gets a
                                   dynamic step when a dynamic rung
                                   is available, else a
                                   dynamic_required unknown naming
                                   the missing engine
        /re missions             — the mission journal
        /re mstatus <id>         — one mission: plan, steps,
                                   reconstructions
        /re mresume <id>         — resume a mission from its
                                   journal
        """
        from ..reverse import (
            ReEngine,
            render_audit,
            render_evidence_card,
            render_graph_answer,
            render_mission,
            render_mission_list,
            render_mission_status,
            render_provision,
            render_status,
            render_unknowns,
        )

        engine = ReEngine(getattr(self, "context", None))
        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else ""

        def _usage() -> str:
            return "\n".join([
                "/re status — engine matrix + store counts",
                "/re inspect <path> — static-inspect a binary "
                "(evidence + unknowns, journaled)",
                "/re dynamic <path> [frida|gdb] — run a target "
                "under the dynamic rung (sandboxed copy, network "
                "dropped; evidence with the rung named)",
                "/re evidence [id] — recent evidence, or one record "
                "with its provenance chain",
                "/re unknowns — open residual unknowns",
                "/re provision — self-provision the deep rungs "
                "(pinned JDK + Ghidra) and report the attempts",
                "/re graph <apk-or-jadx-dir> [callers|callees|class|"
                "search <target>] — the Android reference graph",
                "/re close <id> [observed|derived|inferred] "
                "<resolution> — close an unknown",
                "/re audit — unknowns audit",
                "/re mission <question> -- <target> [target…] — "
                "work a mission over the rungs (verified "
                "reconstruction per target)",
                "/re missions — the mission journal",
                "/re mstatus <id> — one mission: plan, steps, "
                "reconstructions",
                "/re mresume <id> — resume a mission from its "
                "journal",
            ])

        if verb in ("", "status"):
            return render_status(engine.status())
        if verb == "inspect":
            if len(parts) < 2:
                return "usage: /re inspect <path>"
            res = engine.inspect_path(" ".join(parts[1:]))
            if res.get("error"):
                return f"⚠️ {res['error']}"
            return str(res["card_text"])
        if verb == "dynamic":
            if len(parts) < 2:
                return "usage: /re dynamic <path> [frida|gdb]"
            rung = "auto"
            path_parts = parts[1:]
            if path_parts[-1].lower() in ("frida", "gdb", "auto"):
                rung = path_parts[-1].lower()
                path_parts = path_parts[:-1]
            if not path_parts:
                return "usage: /re dynamic <path> [frida|gdb]"
            res = engine.run_dynamic(" ".join(path_parts), rung=rung)
            if res.get("error"):
                return f"⚠️ {res['error']}"
            return str(res["card_text"])
        if verb == "evidence":
            if len(parts) < 2:
                payload = engine.evidence_list(limit=10)
                rows = payload["evidence"]
                if not rows:
                    return ("no evidence recorded yet — "
                            "/re inspect <path> makes the first record")
                lines = ["recent evidence:"]
                for row in rows:
                    lines.append(
                        f"  {row['evidence_id']} · "
                        f"{row['predicate_type']} · "
                        f"{row['subject_name']}")
                return "\n".join(lines)
            return render_evidence_card(engine.evidence(parts[1]))
        if verb == "unknowns":
            payload = engine.unknowns(status="open")
            return render_unknowns(payload["unknowns"],
                                   title="open residual unknowns")
        if verb == "audit":
            return render_audit(engine.audit())
        if verb == "mission":
            body = (tail or "").strip().split(None, 1)
            rest = body[1] if len(body) > 1 else ""
            if " -- " not in rest:
                return ("usage: /re mission <question> -- "
                        "<target> [target…]")
            question, _, target_text = rest.partition(" -- ")
            targets = target_text.split()
            if not question.strip() or not targets:
                return ("usage: /re mission <question> -- "
                        "<target> [target…]")
            res = engine.run_mission(question.strip(), targets)
            if res.get("error"):
                return f"⚠️ {res['error']}"
            return render_mission(res)
        if verb == "missions":
            return render_mission_list(engine.mission_list(limit=10))
        if verb in ("mstatus", "mission-status"):
            if len(parts) < 2:
                return "usage: /re mstatus <mission-id>"
            payload = engine.mission(parts[1])
            if payload.get("error"):
                return f"⚠️ {payload['error']}"
            return render_mission_status(payload)
        if verb in ("mresume", "mission-resume"):
            if len(parts) < 2:
                return "usage: /re mresume <mission-id>"
            res = engine.resume_mission(parts[1])
            if res.get("error"):
                return f"⚠️ {res['error']}"
            return render_mission(res)
        if verb == "provision":
            return render_provision(engine.provision_engines())
        if verb == "graph":
            # /re graph <path> [callers|callees|class|search <target>]
            rest = (tail or "").strip().split(None, 1)
            body = rest[1] if len(rest) > 1 else ""
            bits = body.rsplit(None, 2)
            queries = ("callers", "callees", "class", "search")
            if len(bits) == 3 and bits[1].lower() in queries:
                path, query, target = bits[0], bits[1].lower(), bits[2]
                payload = engine.android_query(path, query, target)
            elif body:
                payload = engine.android_graph_build(body)
            else:
                return ("usage: /re graph <apk-or-jadx-dir> "
                        "[callers|callees|class|search <target>]")
            if payload.get("error"):
                return f"⚠️ {payload['error']}"
            return render_graph_answer(payload)
        if verb == "close":
            if len(parts) < 3:
                return ("usage: /re close <unknown-id> "
                        "[observed|derived|inferred] <resolution>")
            rest = parts[2:]
            confidence = "inferred"
            if rest and rest[0].lower() in (
                    "observed", "derived", "inferred"):
                confidence = rest[0].lower()
                rest = rest[1:]
            authority = ("analyst-inference" if confidence == "inferred"
                         else "shipped-artifact")
            out = engine.close_unknown(
                parts[1], status="resolved",
                resolution=" ".join(rest),
                resolution_authority=authority,
                resolution_confidence=confidence)
            if out.get("error"):
                return f"⚠️ {out['error']}"
            unk = out["unknown"]
            return (f"closed {unk['unknown_id']} as resolved "
                    f"({authority} / {confidence}): {unk['resolution']}")
        return _usage()

    def _control_pump(self, tail: str, chat_key: str) -> str:
        """/pump — the pump.fun intelligence desk (signals only).

        /pump board [min=0.6 rug=0.3 mom=0.45 candidates watched
                           limit=10] — the ranked board of live
                           candidates, watched mints pinned first
        /pump open       — open calls with live progress to target /
                           invalidation, time to expiry
        /pump status     — launches, dossiers, call calibration, feeds
        /pump watch      — one intake + evaluation cycle now
        /pump study      — grade due calls, recompute dev profiles,
                           rebuild the wallet graph, recalibrate,
                           shelve into the Library
        /pump dossier <mint> — the full evidence record for a token
        /pump calls      — the call ledger (graded in the open)
        /pump wallet <addr> — a wallet's graph record (realized PnL)
        /pump graph      — the smart-money graph: graded wallets,
                           cohorts
        /pump attention <mint> — organic vs manufactured attention
        /pump learn      — score parameter version + recalibrations
        /pump shelf <query> — search the Library shelf
        /pump sources    — the desk's feeds on the shared registry
        /pump watch dev|smart <wallet> — track a wallet
        /pump watch mint <mint> — pin a token on the board
        /pump unwatch <wallet|mint> — stop tracking a wallet or token
        /pump provision [service] — keyed RPC tier state / drive
        """
        from ..pumpdesk import PumpDesk, render_calls, render_dossier, render_status

        desk = PumpDesk(getattr(self, "context", None))
        parts = (tail or "").strip().split(None, 2)
        verb = parts[0].lower() if parts else ""

        def _usage() -> str:
            return ("/pump board [min=0.6 rug=0.3 mom=0.45 candidates "
                    "watched limit=10] — ranked live candidates\n"
                    "/pump open — open calls with live progress\n"
                    "/pump status — launches, dossiers, call "
                    "calibration vs the graduation base rate, feeds\n"
                    "/pump watch — run one intake + evaluation cycle "
                    "now (publishes calls)\n"
                    "/pump study — grade due calls, recompute dev "
                    "profiles\n"
                    "/pump dossier <mint> — curve state in SOL, dev "
                    "rug history, block-0 absorption, gate verdict\n"
                    "/pump calls — the call ledger\n"
                    "/pump wallet <addr> — a wallet's realized-PnL "
                    "record in the smart-money graph\n"
                    "/pump graph — graded wallets + cohorts\n"
                    "/pump attention <mint> — organic vs manufactured "
                    "attention verdict\n"
                    "/pump learn — scoring parameter version + the "
                    "recalibration journal\n"
                    "/pump shelf <query> — search the Library shelf "
                    "of dossiers + wallets\n"
                    "/pump sources — memecoin feeds on the registry\n"
                    "/pump watch dev|smart <wallet> — track a wallet\n"
                    "/pump watch mint <mint> — pin a token on the "
                    "board\n"
                    "/pump unwatch <wallet|mint>\n"
                    "/pump provision [helius] — keyed RPC tier state, "
                    "or drive provisioning\n"
                    "signals only — the desk never trades")

        if verb in ("", "help"):
            return _usage()
        if verb == "board":
            from ..pumpdesk.board import parse_board_filters
            filters, bad = parse_board_filters(" ".join(parts[1:]))
            view = desk.board_view(**filters)
            out = view["rendered"]
            if bad:
                out += ("\n(ignored filter token(s): "
                        + ", ".join(bad) + ")")
            return out
        if verb == "open":
            return desk.open_view()["rendered"]
        if verb == "status":
            return render_status(desk.status())
        if verb == "watch" and len(parts) >= 2 and \
                parts[1].lower() in ("dev", "smart", "mint"):
            kind = parts[1].lower()
            if len(parts) < 3 or not parts[2].strip():
                return (f"usage: /pump watch {kind} "
                        f"{'<wallet>' if kind != 'mint' else '<mint>'}")
            rest = parts[2].strip().split(None, 1)
            target = rest[0]
            note = rest[1].strip() if len(rest) > 1 else ""
            if kind == "dev":
                desk.store.watch_dev(target, note=note or "via /pump")
                return f"watching dev wallet {target}"
            if kind == "smart":
                desk.store.watch_smart(target, note=note or "via /pump")
                return f"watching smart wallet {target}"
            from ..pumpdesk.board import valid_mint
            if not valid_mint(target):
                return f"{target!r} is not a valid token mint"
            desk.store.watch_mint(target, note=note or "via /pump")
            return (f"watching token {target} — pinned first on "
                    f"/pump board")
        if verb == "watch":
            rep = desk.watch_cycle(deliver=True)
            lines = ["pump watch cycle:"]
            for pub in rep.get("calls", []):
                c = pub["call"]
                lines.append(
                    f"  CALL {c['symbol'] or c['mint'][:8]}: entry "
                    f"{c['entry_mc_sol']:.1f} SOL mcap → target "
                    f"{c['target_mc_sol']:.1f} — {pub.get('detail', '')}")
            for r in rep.get("no_call_reasons", [])[:8]:
                lines.append(f"  no call: {r}")
            fe = rep.get("frontend") or {}
            if fe.get("error"):
                lines.append(f"  frontend poll failed: {fe['error']}")
            else:
                lines.append(f"  frontend: {fe.get('promoted', 0)} "
                             f"candidates of {fe.get('rows', 0)} rows")
            return "\n".join(lines)
        if verb == "unwatch":
            if len(parts) < 2:
                return "usage: /pump unwatch <wallet|mint>"
            wallet = parts[1].strip()
            gone = desk.store.unwatch(wallet)
            return (f"stopped watching {wallet}" if gone
                    else f"{wallet} was not on a watchlist")
        if verb == "study":
            rep = desk.study_cycle()
            sc = rep.get("scoring") or {}
            g = rep.get("graph") or {}
            ln = rep.get("learning") or {}
            sh = rep.get("shelved") or {}
            return (f"pump study: {sc.get('scored_now', 0)} calls "
                    f"graded ({sc.get('wins_now', 0)} wins); "
                    f"{rep.get('dev_profiles', 0)} dev profiles; "
                    f"{rep.get('serial_ruggers', 0)} serial ruggers "
                    f"auto-watched; wallet graph: "
                    f"{g.get('wallets', 0)} wallets "
                    f"({g.get('graded', 0)} graded, "
                    f"{g.get('clusters', 0)} cohorts); learning: "
                    f"{ln.get('status', 'n/a')}; shelved "
                    f"{sh.get('dossiers', 0)} dossiers + "
                    f"{sh.get('wallets', 0)} wallets into the Library")
        if verb == "dossier":
            if len(parts) < 2:
                return "usage: /pump dossier <mint>"
            mint = parts[1].strip()
            d = desk.refresh_dossier(mint)
            from ..pumpdesk.score import evaluate
            v = evaluate(d, smart_wallets=desk.store.watched_smart())
            return (render_dossier(d)
                    + f"\nverdict: {v.verdict} (composite "
                      f"{v.composite:.2f}, rug {v.rug_risk:.2f}, "
                      f"manipulation {v.manipulation:.2f}, momentum "
                      f"{v.momentum:.2f})\n  {v.evidence}")
        if verb == "calls":
            calls = [c.to_dict() for c in desk.calls.log.calls()]
            return render_calls(calls)
        if verb == "wallet":
            if len(parts) < 2:
                return "usage: /pump wallet <addr>"
            return desk.wallet_view(parts[1].strip())["rendered"]
        if verb == "graph":
            return desk.graph_view()["rendered"]
        if verb == "attention":
            if len(parts) < 2:
                return "usage: /pump attention <mint>"
            return desk.attention_view(parts[1].strip())["rendered"]
        if verb == "learn":
            return desk.learn_view()["rendered"]
        if verb == "shelf":
            if len(parts) < 2:
                return "usage: /pump shelf <query>"
            return desk.shelf_view(" ".join(parts[1:]))["rendered"]
        if verb == "sources":
            from ..pumpdesk.sources import pump_status
            st = pump_status(desk.registry)
            if not st["sources"]:
                return "no memecoin sources registered yet"
            return "\n".join(
                f"{s['domain']} — {s['health']} ({s['origin']})"
                for s in st["sources"])
        if verb == "provision":
            from ..pumpdesk.sources import ensure_provisioning
            ids = ensure_provisioning()
            arg = parts[1].strip() if len(parts) > 1 else ""
            if arg:
                from ...accounts.provisioning import get_provision_service
                svc = get_provision_service(arg)
                if svc is None or svc.id not in ids:
                    return (f"{arg!r} is not a pump desk service — "
                            f"the desk provisions: {', '.join(ids)}")
                return self._run_provision_drive(svc.id,
                                                 chat_key=chat_key)
            import os
            present = bool(os.environ.get("HELIUS_API_KEY", "").strip())
            return ("pump desk keyed services in self-provisioning: "
                    + ", ".join(ids)
                    + f"\n  helius (HELIUS_API_KEY): "
                      f"{'present' if present else 'MISSING'}"
                    + "\ndrive it with /pump provision helius (owner's "
                      "own account; the key is validated live, then "
                      "vaulted)")
        return f"unknown /pump verb {verb!r}\n{_usage()}"

    def _control_predict(self, tail: str, chat_key: str, *,
                         message: Any = None) -> str:
        """The prediction pit — unlocked by beating challenges.

        /predict <stake> <over|under> <1-99>
        Call the d100 roll: stake coins, win 2x on a correct call.
        Unlocked via the 'High Roller' (craps) or 'Boss Hunter' (raid)
        achievements — see nomorals/games/unlocks.py.
        """
        import random

        def _usage() -> str:
            return ("/predict <stake> <over|under> <1-99>\n"
                    "call the d100 roll — a correct call pays 2x your stake.\n"
                    "example: /predict 50 over 60")

        parts = (tail or "").strip().split()
        if len(parts) != 3:
            return _usage()
        try:
            stake = int(parts[0])
        except ValueError:
            return _usage()
        side = parts[1].lower()
        try:
            line = int(parts[2])
        except ValueError:
            return _usage()
        if stake <= 0 or side not in ("over", "under") or not 1 <= line <= 99:
            return _usage()

        player = self._game_player(message) if message is not None else None
        if player is None:
            return "predict needs a chat sender — run it where you play."
        engine = self._game_engine()
        store = engine.store
        new_balance = store.spend_coins(player, stake, "predict:stake")
        if new_balance is None:
            prof = store.get_for(player)
            return (f"stake is 🪙 {stake} but you only have 🪙 {prof.coins} — "
                    "win games to earn more.")

        roll = random.randint(1, 100)
        won = roll > line if side == "over" else roll < line
        if won:
            payout = stake * 2
            balance = store.add_coins(player, payout, "predict:win")
            return (f"\U0001f3b2 rolled {roll} — {side} {line}: "
                    f"you called it! +{payout} 🪙 (balance 🪙 {balance})")
        balance = store.get_for(player).coins
        return (f"\U0001f3b2 rolled {roll} — {side} {line}: missed it. "
                f"-{stake} 🪙 (balance 🪙 {balance})")
