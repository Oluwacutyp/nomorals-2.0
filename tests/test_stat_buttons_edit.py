"""Stat buttons edit in place (owner live defect 2026-12-03).

Three +mana taps spawned three messages ("Mana +1 → 1 (14 unspent
left)", "→ 2 (13 …)", "→ 3 (12 …)"). The stats flow is a live
session on Telegram — the sheet, the spends, the failed spend, and
the profile it links to are renders of ONE message, edited in place.
WhatsApp keeps fresh sends (the owner's word: edit-in-place there
is not a promise to lean on).

Failing-first: on the pre-fix tree the Telegram renders declare no
session, so every tap is a fresh send.
"""

from __future__ import annotations

import unicodedata
import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.players import Player
from nomorals.games.stats import StatStore
from nomorals.social.chat.tgbot_buttons import ActionableMessage
from nomorals.storage.db import Database


class _Stub(RuntimeGamesMixin):
    """A runtime with a real engine and no-op side channels."""

    def __init__(self, db):
        self.context = SimpleNamespace(db=db)
        self.sent: list = []

    def _game_send(self, chat, text):
        self.sent.append((chat, text))

    def _game_suggest(self, name):
        return None

    def _group_system_blocked(self, chat_key):
        return False

    def _group_coin_sink(self, *args, **kwargs):
        return None

    def _group_wager_purse(self, *args, **kwargs):
        return None

    def _game_table_sink(self, room, event):
        return None

    def _live_session_registry(self):
        class _Registry:
            def lookup(self, *args, **kwargs):
                return None

        return _Registry()

    def _relay_send(self, chat_key, text, **kwargs):
        self.sent.append((chat_key, text))
        return True


def _make_stub():
    db = Database(":memory:")
    db.migrate()
    stub = _Stub(db)
    tg = Player(key="telegram-bot:alice", platform="telegram-bot",
                name="Alice")
    wa = Player(key="whatsapp:2348012345678", platform="whatsapp",
                name="Alice")
    local = Player(key="local:alice", platform="local", name="Alice")
    return stub, db, tg, wa, local


def _grant(stub, player, level=6):
    """15 unspent points (levels 2–6 × 3) — the screenshot's 14/13/12
    after three +mana taps."""
    StatStore(stub.context.db).grant_level_points(player.key, level)


def _fold(text):
    """NFKC-fold decorative glyphs (mathematical digits) to plain
    text before matching copy pins (wave-49/55 glyph class)."""
    return unicodedata.normalize("NFKC", text or "")


def _cmds(out):
    if isinstance(out, ActionableMessage):
        return [(label, data) for row in (out.buttons or [])
                for label, data in row]
    return []


class StatsSessionDeclarationTests(unittest.TestCase):
    def setUp(self):
        self.stub, self.db, self.tg, self.wa, self.local = _make_stub()

    def tearDown(self):
        self.stub._game_engine().shutdown()

    def test_display_declares_stats_session_on_telegram(self):
        out = self.stub._control_stats("", player=self.tg)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "stats")
        # session_edit rides on the opener too: a Back tap from the
        # profile whose tap stamp is lost must find the recorded
        # message instead of spawning a second sheet; with nothing
        # recorded the opener still posts fresh (live_session law).
        self.assertTrue(out.session_edit)

    def test_spend_declares_session_edit_on_telegram(self):
        _grant(self.stub, self.tg)
        out = self.stub._control_stats("mana 1", player=self.tg)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "stats")
        self.assertTrue(out.session_edit)
        self.assertIn("Mana +1 → 1 (14 unspent left).", _fold(out.text))
        self.assertIn(("+mana", "stats mana 1"), _cmds(out))
        self.assertIn(("👤 Profile", "game profile"), _cmds(out))

    def test_failed_spend_is_a_session_edit_with_reason_on_telegram(self):
        # No points granted: the tap fails, honestly, in place.
        out = self.stub._control_stats("mana 1", player=self.tg)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "stats")
        self.assertTrue(out.session_edit)
        self.assertIn("only 0 unspent point(s)", _fold(out.text))
        # No +attr buttons with nothing to spend — Profile stays,
        # and the stats rows gained an Analysis button (game-UX lane
        # 2026-12-03: the records surface lives on the stats rows).
        self.assertEqual(_cmds(out), [("👤 Profile", "game profile"),
                                      ("📊 Analysis", "game analysis from:stats")])

    def test_whatsapp_declares_no_session(self):
        _grant(self.stub, self.wa)
        shown = self.stub._control_stats("", player=self.wa)
        self.assertIsInstance(shown, ActionableMessage)
        self.assertEqual(getattr(shown, "session", ""), "")
        spent = self.stub._control_stats("mana 1", player=self.wa)
        self.assertIsInstance(spent, ActionableMessage)
        self.assertEqual(getattr(spent, "session", ""), "")
        self.assertFalse(getattr(spent, "session_edit", False))
        self.assertIn("Mana +1 → 1 (14 unspent left).", _fold(spent.text))

    def test_whatsapp_failed_spend_is_the_bare_reason(self):
        # Exactly today's behaviour: a plain string, no buttons,
        # no session — the fresh send stays a fresh send.
        out = self.stub._control_stats("mana 1", player=self.wa)
        self.assertIsInstance(out, str)
        self.assertIn("only 0 unspent point(s)", _fold(out))

    def test_local_declares_no_session(self):
        _grant(self.stub, self.local)
        shown = self.stub._control_stats("", player=self.local)
        self.assertEqual(getattr(shown, "session", ""), "")
        spent = self.stub._control_stats("mana 1", player=self.local)
        self.assertEqual(getattr(spent, "session", ""), "")
        self.assertFalse(getattr(spent, "session_edit", False))


class StatsProfileSessionTests(unittest.TestCase):
    def setUp(self):
        self.stub, self.db, self.tg, self.wa, self.local = _make_stub()

    def tearDown(self):
        self.stub._game_engine().shutdown()

    def test_profile_is_a_stats_session_edit_on_telegram(self):
        out = self.stub._control_game("profile", "telegram-bot:alice",
                                      player=self.tg, kind="dm")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "stats")
        self.assertTrue(out.session_edit)
        self.assertIn(("📊 My stats", "stats"), _cmds(out))

    def test_profile_carries_no_session_off_telegram(self):
        out = self.stub._control_game("profile", "local:alice",
                                      player=self.local, kind="dm")
        self.assertEqual(getattr(out, "session", ""), "")
        self.assertFalse(getattr(out, "session_edit", False))
        # The way back rides everywhere — it is just a button.
        self.assertIn(("📊 My stats", "stats"), _cmds(out))


if __name__ == "__main__":
    unittest.main()
