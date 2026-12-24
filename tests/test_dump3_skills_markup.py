"""Dump-3 defect 2: literal ``<name>`` / ``<first>`` / ``<second>``
placeholders in the skills views break the live-session edit.

The skills list/school/combos texts carry prose placeholders in angle
brackets, and every stamped control reply goes out as HTML (the stamp
is ``<i>Powered by peacethefirst</i>``), so Telegram rejects the edit
with "Unsupported start tag". Two layers are pinned here:
(a) the skills producers carry no angle-bracket placeholders at all;
(b) the send funnel escapes any non-whitelisted tag before an HTML
send, so the whole latent class (other ``<name|...>`` usage strings)
cannot break a send the same way.
"""
from __future__ import annotations

import re
import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.social.chat.base import SendResult
from nomorals.social.chat.typography import STAMP_HTML, escape_unknown_html_tags
from nomorals.storage.db import Database
from tests.test_command_progress_funnel import _rt
from tests.test_commandbuttons import _chat, _msg

# Telegram's allowed HTML tags (Bot API). Anything else in angle
# brackets is not markup and must never reach the parser as a tag.
ALLOWED_TAGS = {
    "b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
    "a", "code", "pre", "blockquote", "tg-spoiler",
}


def _only_allowed_tags(text: str) -> bool:
    for m in re.finditer(r"<(/?)([A-Za-z][A-Za-z0-9_-]*)", text):
        if m.group(2).lower() not in ALLOWED_TAGS:
            return False
    return True


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


def _make():
    db = Database(":memory:")
    db.migrate()
    engine = GameEngine(Ctx(db), send=lambda chat, text: None)
    stub = SimpleNamespace(context=SimpleNamespace())
    stub._game_engine = lambda: engine
    return engine, db, stub


def _player(engine, uid="456", name="Ada", coins=0, xp=0):
    p = Player.from_sender("telegram", uid, name)
    if coins:
        engine.store.add_coins(p, coins, "test")
    if xp:
        engine.store.add_xp(p.key, xp)
    return p


def _text(reply):
    return getattr(reply, "text", reply) or ""


def _learned_player(engine, stub):
    # war_cry is cheap and level-1: learn it so the list view has a
    # LEARNED section and the footer lines that carried the placeholders.
    from nomorals.games.skills import SKILL_CATALOG
    defn = SKILL_CATALOG["war_cry"]
    # war_cry needs level 2 (60 XP): a fresh player is level 1.
    p = _player(engine, coins=defn.cost + 100, xp=100)
    reply = RuntimeGamesMixin._control_skills(
        stub, f"learn {defn.slug}", player=p)
    assert "learned" in _text(reply), _text(reply)
    return p


class SkillsMarkupTests(unittest.TestCase):
    def test_list_view_has_no_angle_placeholders(self):
        engine, _, stub = _make()
        p = _learned_player(engine, stub)
        text = _text(RuntimeGamesMixin._control_skills(stub, "", player=p))
        self.assertNotIn("<name>", text)
        self.assertNotIn("<first>", text)
        self.assertNotIn("<second>", text)
        self.assertTrue(_only_allowed_tags(text), text)

    def test_school_view_has_no_angle_placeholders(self):
        engine, _, stub = _make()
        p = _learned_player(engine, stub)
        text = _text(RuntimeGamesMixin._control_skills(
            stub, "school", player=p))
        self.assertNotIn("<name>", text)
        self.assertTrue(_only_allowed_tags(text), text)

    def test_combos_view_has_no_angle_placeholders(self):
        engine, _, stub = _make()
        p = _learned_player(engine, stub)
        text = _text(RuntimeGamesMixin._control_skills(
            stub, "combos", player=p))
        self.assertNotIn("<first>", text)
        self.assertNotIn("<second>", text)
        self.assertTrue(_only_allowed_tags(text), text)

    def test_usage_has_no_angle_placeholders(self):
        engine, _, stub = _make()
        p = _player(engine)
        text = _text(RuntimeGamesMixin._control_skills(
            stub, "bogusverb", player=p))
        self.assertNotIn("<name>", text)
        self.assertTrue(_only_allowed_tags(text), text)


class EscapeUnknownHtmlTagsTests(unittest.TestCase):
    def test_unknown_tags_escaped_whitelisted_kept(self):
        text = ("<b>bold</b> <i>it</i> <code>code</code> "
                "<a href=\"https://x\">link</a> "
                "<blockquote expandable>detail</blockquote> "
                "skill <name> combo <first> + <second>")
        out = escape_unknown_html_tags(text)
        self.assertIn("<b>bold</b>", out)
        self.assertIn("<i>it</i>", out)
        self.assertIn("<code>code</code>", out)
        self.assertIn("<a href=\"https://x\">link</a>", out)
        self.assertIn("<blockquote expandable>detail</blockquote>", out)
        self.assertNotIn("<name>", out)
        self.assertNotIn("<first>", out)
        self.assertNotIn("<second>", out)
        self.assertIn("&lt;name>", out)
        self.assertTrue(_only_allowed_tags(out), out)

    def test_stray_lt_and_closing_tags(self):
        self.assertEqual(escape_unknown_html_tags("a < b"), "a < b")
        self.assertEqual(escape_unknown_html_tags("</b> done"),
                         "</b> done")
        self.assertEqual(
            escape_unknown_html_tags("use <name|email|phone> here"),
            "use &lt;name|email|phone> here")

    def test_plain_text_untouched(self):
        self.assertEqual(escape_unknown_html_tags("plain words"),
                         "plain words")


class _RecGateway:
    """gateway.send that records the exact text + parse_mode."""

    def __init__(self, adapter):
        self.adapters = {"telegram-bot": adapter,
                         "telegram-personal": adapter}
        self.sent: list = []

    def send(self, platform, chat, text, **kw):
        self.sent.append((str(text or ""), kw.get("parse_mode", "")))
        return SendResult(ok=True, platform=platform, message_id="701")


class _RecAdapter:
    pass


class ControlReplySanitizerTests(unittest.TestCase):
    def test_control_reply_sends_parseable_html(self):
        # The exact live shape: a control reply whose body carries a
        # stray placeholder AND real markup. What the adapter receives
        # must parse as Telegram HTML: placeholder escaped, markup
        # and stamp intact.
        gw = _RecGateway(_RecAdapter())
        rt = _rt(_RecAdapter(), gw)
        msg = _msg(_chat(), text="/skill")
        rt._send_control_reply(
            msg, "cast with skill <name> and <b>bold</b>")
        self.assertEqual(len(gw.sent), 1)
        text, mode = gw.sent[0]
        self.assertEqual(mode, "HTML")
        self.assertNotIn("<name>", text)
        self.assertIn("&lt;name&gt;", text)
        self.assertIn("<b>bold</b>", text)
        self.assertIn(STAMP_HTML, text)
        self.assertTrue(_only_allowed_tags(text), text)
