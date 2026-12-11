"""Wide inline buttons, live-edit spin, and the arena fast tick.

Covers the feat/inline-buttons-wide work:

* every adaptive kind (old and new) earns a keyboard whose
  callbacks are routable commands — no dead buttons;
* the Notifier's producer-kind map lands on a kind that earns
  a keyboard, so no proactive push goes out buttonless;
* the personal-kind strips for the new kinds are keyboards too;
* the media path can carry a kind (gateway.send_file +
  TelegramBotAdapter.send_media declare output_kind/output_meta);
* slots spins as a live edit on the SAME message (frame 0 sent,
  one reel per second, settled result with buttons last);
* the arena 120s countdown ticks every second on an absolute
  grid — no 6-second jumps — and the display rounds up so the
  first visible value is the full timeout, not timeout-1.
"""
from __future__ import annotations

import inspect
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.adaptive_buttons import (
    OUTPUT_KINDS,
    adaptive_buttons_for,
)
from nomorals.social.chat.control import CONTROL_COMMANDS
from nomorals.social.chat.tgbot_buttons import (
    check_callback_data,
    personal_buttons_for,
)

# Callbacks whose first word is a command the control funnel
# routes: the button tap re-enters dispatch and does the thing.
# "game ..." / "schedule ..." subcommands ride their parent
# command; "remember ..." / "searchdeep ..." are commands too.
_ROUTABLE_FIRST_WORDS = set(CONTROL_COMMANDS) | {"remember", "searchdeep"}


def _callbacks(keyboard):
    """Every (label, callback) pair in a keyboard, flattened."""
    out = []
    for row in keyboard or []:
        for item in row:
            if isinstance(item, dict):
                out.append((item.get("text", ""), item.get("callback_data", "")))
            else:
                out.append((item[0], item[1]))
    return out


class WideButtonsTests(unittest.TestCase):
    def test_every_adaptive_kind_earns_a_keyboard(self):
        """Each kind in OUTPUT_KINDS returns a non-empty keyboard
        with routable, in-budget callbacks."""
        payloads = {
            "scheduled": {"job": "memory-consolidation", "ok": False},
            "search": {"query": "arena stats"},
            "pulse_stories": {"batch": "b1", "page": 1, "pages": 3},
            "pulse": {"proposals": ["p1"]},
            "game": {},
            "memory": {},
            "motivation": {"kind": "motivation"},
        }
        for kind in sorted(OUTPUT_KINDS):
            if kind in ("command", "tool"):
                # By design: no generic action worth a button.
                continue
            kb = adaptive_buttons_for(
                output_kind=kind, payload=payloads.get(kind),
                # The game kind falls through to content patterns
                # when its payload declares no actions: a settle
                # text is what earns the rematch strip.
                text="🏁 slots — final" if kind == "game" else "")
            self.assertIsNotNone(kb, f"{kind} earned no keyboard")
            pairs = _callbacks(kb)
            self.assertTrue(pairs, f"{kind} keyboard is empty")
            for label, cb in pairs:
                self.assertTrue(label.strip(), f"{kind} has a blank label")
                self.assertTrue(cb.strip(), f"{kind} has a blank callback")
                first = cb.split()[0]
                self.assertIn(
                    first, _ROUTABLE_FIRST_WORDS,
                    f"{kind}: callback {cb!r} is not a routable command")
                check_callback_data(cb)  # raises when over the budget

    def test_notifier_kinds_all_map_to_a_keyboard(self):
        """Every producer kind the Notifier maps earns a strip —
        the buttonless-push chokepoint is closed."""
        from nomorals.agents.notifier import _KIND_OUTPUT_KINDS

        for producer, kind in sorted(_KIND_OUTPUT_KINDS.items()):
            self.assertIn(kind, OUTPUT_KINDS,
                          f"producer {producer} maps to unknown kind {kind}")
            payload = None
            if kind == "scheduled":
                payload = {"job": "memory-consolidation", "ok": False}
            elif kind == "pulse":
                payload = {"proposals": ["p1"]}
            kb = adaptive_buttons_for(output_kind=kind, payload=payload)
            self.assertIsNotNone(
                kb, f"producer {producer} (kind {kind}) earned no keyboard")

    def test_personal_kind_strips_are_routable(self):
        """The personal-kind table entries for the new kinds are
        keyboards with routable callbacks, on every surface that
        derives from them."""
        for kind in ("schedule", "digest", "news", "arena",
                     "health", "finance", "mission"):
            kb = personal_buttons_for("", last_command=kind)
            self.assertIsNotNone(kb, f"personal strip for {kind} is None")
            for label, cb in _callbacks(kb):
                first = cb.split()[0]
                self.assertIn(first, _ROUTABLE_FIRST_WORDS,
                              f"{kind}: callback {cb!r} is not routable")
                check_callback_data(cb)
        # /research earns its strip from the query it ran: re-run
        # + save that query (a bare "research" with no query earns
        # nothing by design — there is nothing to re-run).
        kb = personal_buttons_for("", last_command="research arena stats")
        self.assertIsNotNone(kb)
        for label, cb in _callbacks(kb):
            first = cb.split()[0]
            self.assertIn(first, _ROUTABLE_FIRST_WORDS,
                          f"research: callback {cb!r} is not routable")
            check_callback_data(cb)

    def test_media_path_carries_a_kind(self):
        """gateway.send_file and the bot's send_media both declare
        output_kind/output_meta, so a media-headed output can earn
        its adaptive keyboard instead of going out bare."""
        from nomorals.social.chat.gateway import ChatGateway
        from nomorals.social.chat.telegram import TelegramBotAdapter

        send_file_params = inspect.signature(ChatGateway.send_file).parameters
        self.assertIn("output_kind", send_file_params)
        self.assertIn("output_meta", send_file_params)
        send_media_params = inspect.signature(
            TelegramBotAdapter.send_media).parameters
        self.assertIn("output_kind", send_media_params)
        self.assertIn("output_meta", send_media_params)


class SpinLiveEditTests(unittest.TestCase):
    def test_spin_frames_land_one_reel_at_a_time(self):
        """Frame 0 spins, frame 1 lands reel 0, frame 2 lands
        reels 0-1; the settled result is the final frame."""
        from nomorals.games.games.casino import SlotsGame

        reels = ["🍒", "🔔", "7️⃣"]
        frames = SlotsGame.spin_frames(reels)
        self.assertEqual(len(frames), 3)
        self.assertNotIn("🍒", frames[0])
        self.assertIn("🍒", frames[1])
        self.assertNotIn("🔔", frames[1])
        self.assertIn("🍒", frames[2])
        self.assertIn("🔔", frames[2])
        self.assertNotIn("7️⃣", frames[2])

    def test_spin_stores_frames_for_the_animator(self):
        """on_move('spin') records the frames in room state so
        the runtime animator can drive them."""
        from nomorals.games.engine import GameEngine
        from nomorals.games.games.casino import SlotsGame
        from nomorals.games.players import Player
        from nomorals.storage.db import Database

        db = Database(":memory:")
        db.migrate()
        engine = GameEngine(SimpleNamespace(db=db),
                            send=lambda chat, text: None)
        engine.games["slots"] = SlotsGame()
        player = Player.from_sender("telegram", "111", "Ada")
        engine.store.add_coins(player, 500, reason="seed funding")
        room, _ = engine.start("telegram:spin1", "slots", player,
                               kind="dm")
        engine.move("telegram:spin1", "bet 10", player, kind="dm")
        out = engine.move("telegram:spin1", "spin", player, kind="dm")
        frames = room.state.get("_spin_frames") or []
        self.assertEqual(len(frames), 3)
        self.assertIn(room.state["reels"][0], frames[1])
        self.assertIn(room.state["reels"][1], frames[2])
        self.assertTrue(any("win" in line or "lose" in line
                            or "matching" in line for line in out))

    def test_quickstart_spin_animates_end_to_end(self):
        """The real /slots path: the quickstart returns frame 0
        (spinning), the funnel records that message under the
        slots session, and the animator edits it in place — frames
        then the settled result with buttons — with no fresh send."""
        from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
        from nomorals.games.engine import GameEngine
        from nomorals.games.games.casino import SlotsGame
        from nomorals.games.players import Player
        from nomorals.social.chat.control import parse_control
        from nomorals.social.chat.live_session import LiveSessionRegistry
        from nomorals.storage.db import Database

        db = Database(":memory:")
        db.migrate()
        engine = GameEngine(SimpleNamespace(db=db),
                            send=lambda chat, text: None)
        engine.games["slots"] = SlotsGame()
        player = Player.from_sender("telegram", "111", "Ada")
        engine.store.add_coins(player, 500, reason="seed funding")

        edits: list[dict] = []
        sends: list[dict] = []

        class _Adapter:
            def queue_live_edit(self, chat, message_id, text, **kwargs):
                edits.append({"at": time.monotonic(), "message_id": message_id,
                              "text": text, "buttons": kwargs.get("buttons")})
                return True

        class _Gateway:
            def __init__(self):
                self.adapters = {"telegram": _Adapter()}

            def send(self, platform, chat_key, text, **kwargs):
                sends.append({"text": text})
                return SimpleNamespace(ok=True)

        registry = LiveSessionRegistry()
        rt = RuntimeGamesMixin.__new__(RuntimeGamesMixin)
        rt.context = SimpleNamespace()
        rt._game_engine = lambda: engine
        rt._group_system_blocked = lambda key: False
        rt._live_session_registry = lambda: registry
        rt.gateway = _Gateway()

        parsed = parse_control("/slots 200")
        assert parsed is not None
        verb = (parsed.tail or parsed.arg) if parsed.kind == "game" \
            else parsed.kind + (((" " + parsed.tail)
                                if parsed.tail else ""))
        reply = rt._control_game(verb, chat_key="telegram:qs1",
                                 player=player, kind="dm")
        first = getattr(reply, "text", reply)
        self.assertIn("🎰 spinning…", first)
        self.assertNotIn("you win", first)
        self.assertNotIn("you lose", first)
        # The funnel posts frame 0 and records the live message.
        registry.record("telegram:qs1", "slots", "m1")
        time.sleep(3.6)
        self.assertEqual(len(edits), 3)
        self.assertTrue(all(e["message_id"] == "m1" for e in edits))
        self.assertTrue(any(word in edits[2]["text"]
                            for word in ("you win", "you lose", "matching")),
                        f"final edit is not the settled result: {edits[2]['text']!r}")
        self.assertIsNotNone(edits[2]["buttons"])
        self.assertEqual(sends, [])
        gaps = [b["at"] - a["at"] for a, b in zip(edits, edits[1:])]
        for gap in gaps:
            self.assertLessEqual(gap, 2.0)
            self.assertGreaterEqual(gap, 0.7)
        engine.shutdown()

    def test_animator_edits_same_message_every_second(self):
        """The animator waits for the session message, then edits
        THAT message at 1s intervals — frames, then the settled
        result with its buttons — and never sends a fresh one."""
        from nomorals.agents.partner.runtime_games import RuntimeGamesMixin

        edits = []
        started = time.monotonic()

        class _Adapter:
            def queue_live_edit(self, chat, message_id, text, **kwargs):
                edits.append({"at": time.monotonic() - started,
                              "message_id": message_id, "text": text,
                              "buttons": kwargs.get("buttons")})
                return True

        class _Registry:
            def lookup(self, chat_key, session):
                return "m1" if session == "slots" else ""

        class _Engine:
            def live(self, chat_key):
                return None  # settled table stays settled

        fake = SimpleNamespace(
            gateway=SimpleNamespace(adapters={"telegram": _Adapter()}),
            _live_session_registry=lambda: _Registry(),
            _game_engine=lambda: _Engine(),
        )
        buttons = [[("🔁 Rematch", "game rematch")]]
        RuntimeGamesMixin._animate_slots_spin(
            fake, "telegram:spin1",
            ["[ 🍒 ] [ 🎰 ] [ 🎰 ]\n🎰 spinning…",
             "[ 🍒 ] [ 🔔 ] [ 🎰 ]\n🎰 almost…"],
            "[ 🍒 ] [ 🔔 ] [ 7️⃣ ]\nno match — you lose 🪙 10.",
            buttons)
        time.sleep(3.6)
        self.assertEqual(len(edits), 3)
        self.assertTrue(all(e["message_id"] == "m1" for e in edits),
                        "animation must edit the SAME message")
        self.assertIn("🍒", edits[0]["text"])
        self.assertIn("🔔", edits[1]["text"])
        self.assertIn("no match", edits[2]["text"])
        self.assertEqual(edits[2]["buttons"], buttons)
        gaps = [b["at"] - a["at"] for a, b in zip(edits, edits[1:])]
        for gap in gaps:
            self.assertGreaterEqual(gap, 0.8)
            self.assertLessEqual(gap, 2.0)
        self.assertLessEqual(edits[0]["at"], 1.6)


class ArenaTickTests(unittest.TestCase):
    def _make_duel(self):
        from nomorals.games.engine import GameEngine
        from nomorals.games.games.base import MultiGame
        from nomorals.games.players import Player
        from nomorals.social.chat.base import ChatRef
        from nomorals.social.chat.living_cards import CardHost, CardStore
        from nomorals.storage.db import Database

        class DuelGame(MultiGame):
            name = "dueltest"
            description = "tick rig duel"
            min_players = 2
            max_players = 2
            ai_seats = 0
            move_timeout = 30.0

            def new_state(self, rng, **kw):
                return {"moves": [], "done": False, "winner_key": ""}

            def setup(self, room, mind):
                return "dueltest — ready."

            def on_move(self, room, player, text, mind):
                room.state["moves"].append(text)
                return [f"{player.name} plays {text}."]

            def is_over(self, room):
                return bool(room.state.get("done"))

            def describe_options(self, room):
                return ["strike", "win"]

            def describe_state(self, room):
                return f"moves: {len(room.state.get('moves') or [])}"

        db = Database(":memory:")
        db.migrate()
        engine = GameEngine(SimpleNamespace(db=db),
                            send=lambda chat, text: None)
        engine.games["dueltest"] = DuelGame()
        ada = Player.from_sender("telegram", "111", "Ada")
        bola = Player.from_sender("telegram", "222", "Bola")
        room, _ = engine.start("telegram:tick1", "dueltest", ada,
                               kind="group")
        engine.join("telegram:tick1", bola)
        return engine, room

    def test_countdown_rounds_up_to_the_full_timeout(self):
        """At 0.5s into a 30s turn the card shows 30s left, not
        29s — the floor stole a second at first paint."""
        from nomorals.games import table as table_mod

        engine, room = self._make_duel()
        t0 = 1_700_000_000.0
        room.turn_started = t0
        with mock.patch("time.time", side_effect=lambda: t0 + 0.5):
            card = table_mod.build_table_card(engine, room)
        row = dict(card.rows).get("deadline", "")
        self.assertEqual(row, "30s left")
        with mock.patch("time.time", side_effect=lambda: t0 + 1.5):
            card = table_mod.build_table_card(engine, room)
        self.assertEqual(dict(card.rows).get("deadline"), "29s left")

    def test_fast_tick_decrements_every_second(self):
        """A move-clock table ticks at 1s on an absolute grid, and
        the tick rides the real async live-edit queue: edits land
        ~1s apart even with a 1s edit round-trip (the synchronous
        shape landed every ~2s and jumped by 2 — the old 119 → 113
        in miniature), the deadline drops by exactly 1 per landing,
        and no gap exceeds 2s."""
        import re

        from nomorals.games import table as table_mod
        from nomorals.social.chat.base import ChatRef
        from nomorals.social.chat.live_edit import LiveEditQueue
        from nomorals.social.chat.living_cards import CardHost, CardStore

        engine, room = self._make_duel()
        landed: list[tuple[float, int | None]] = []
        t0 = time.monotonic()

        def _send_fn(chat_id: str, message_id: str, item) -> bool:
            # A 1s edit round-trip, the user's reported case.
            time.sleep(1.0)
            m = re.search(r"(\d+)s left", item.text)
            landed.append((time.monotonic() - t0,
                           int(m.group(1)) if m else None))
            return True

        queue = LiveEditQueue(_send_fn)
        transport = _RecordingTransport()
        host = CardHost(
            CardStore(_db_for_store()), send=transport.send,
            edit=transport.edit,
            queue_edit=lambda chat, message_id, text, buttons=None,
            **kw: queue.submit(str(chat.chat_id), str(message_id),
                               text, buttons=buttons,
                               parse_mode=kw.get("parse_mode", ""),
                               context=chat))
        chat = ChatRef(platform="telegram", chat_id="tick1")

        def _sink(r, event):
            return table_mod.sync_table_card_queued(host, engine, r, chat)

        table_mod.sync_table_card(host, engine, room, chat)
        ticker = table_mod.TableCardTicker(
            engine, _sink, host, "telegram:tick1", interval=1.0)
        thread = ticker.start()
        try:
            time.sleep(6.5)
        finally:
            ticker.stop()
            thread.join(timeout=2.0)
            queue.stop()
        deadlines = [d for _, d in landed]
        self.assertTrue(all(d is not None for d in deadlines),
                        f"edits carry no countdown: {landed}")
        self.assertGreaterEqual(len(landed), 3,
                                f"expected ≥3 queued tick landings, got {landed}")
        for a, b in zip(deadlines, deadlines[1:]):
            self.assertEqual(a - b, 1, f"deadline jumped {a} -> {b}")
        gaps = [b - a for (a, _), (b, _) in zip(landed, landed[1:])]
        for gap in gaps:
            self.assertLessEqual(gap, 2.0, f"tick gap {gap:.2f}s > 2s")
            self.assertGreaterEqual(gap, 0.7, f"tick gap {gap:.2f}s < 0.7s")


def _db_for_store():
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    return db


class _RecordingTransport:
    """Fake chat surface recording sends/edits with timestamps."""

    def __init__(self) -> None:
        self.sends: list[dict] = []
        self.edits: list[dict] = []
        self._t0 = time.monotonic()

    def send(self, platform, chat, text, buttons=None):
        self.sends.append({"at": time.monotonic() - self._t0,
                           "text": text, "buttons": buttons})
        return True, "m1"

    def edit(self, chat, message_id, text, buttons=None):
        self.edits.append({"at": time.monotonic() - self._t0,
                           "text": text, "buttons": buttons})
        return True


if __name__ == "__main__":
    unittest.main()
