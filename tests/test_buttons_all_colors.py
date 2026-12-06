"""Every Telegram inline button carries a real color that means something.

Owner report 2026-12-06 ~13:51 MST: he sees the colored button only on
/status (blue) — he meant EVERY inline button, and the color must mean
something: All errors is an error, so it should be red.

Root cause (audit, see ~/workspace/devon-buttons-all-colors-verify/
BRIEF.md): every Bot API button path funnels through
``TelegramBotAdapter._button_from_item`` → ``design.button_style``,
and the Telethon path / reply-keyboard cells call the same function —
no construction site bypasses derivation. The gap is inside
``button_style`` itself: 44 of 83 sampled real callbacks returned ""
(no verb matched → no style), and ``errors`` mapped to warning →
primary (blue) instead of danger (red).

These tests pin the DONE state from the outside in: every callback
the builders can author yields a real style through ``button_style``
AND through ``_button_from_item`` (the wire form), with the semantic
meaning the owner ordered. No emoji-circle tone marker may appear in
any label — color comes from the platform style only.
"""

import unittest

from nomorals.social.chat.action_schema import BUTTON_STYLES
from nomorals.social.chat.design import button_style

#: The rejected tone markers — color is the platform style, never these.
_TONE_MARKERS = ("🟢", "🔴", "🔵", "🟡", "⚪")

#: Representative texts that drive every ``buttons_for_text`` pattern.
_BUTTONS_FOR_TEXT_SAMPLES = (
    "⚠️ confirm: /quit the thing",
    "modes & mastery — /game <name> pick one",
    "mafia is live — /game join to sit at the table",
    "live game: mafia in this chat",
    "The House wins — 🏁 trivia — final",
    "points and coins credited",
    "🏁 arena — final\nunlocked the title “Gladiator”",
    "🎁 gifting is open\n🎁 gifting",
    "try /game list to see what's on",
    "stacks can't include games",
    "pool empty — /proxy refresh to scrape+test",
    "Tap `/proxy refresh` to rebuild",
    "approve: /research approve — deny: /research deny",
    "coding bot gave up after 3 tries",
    "🎵 picks — pick one\n1. Song A\n2. Song B\npick:abcdef12",
    "🎵 “Sailor Song” by Gigi Perez",
    "🧪 tour — 12 commands probed",
    "read it: /novel read my-story and /novel continue my-story",
)

#: (text, origin) pairs driving the bespoke personal_buttons_for branches.
_PERSONAL_SAMPLES = (
    ("send it again and I'll pick it up", "/search gold"),
    ("help", "/help"),
    ("x", "/toolhub"),
    ("x", "/toolhub proxy"),
    ("⏳ cooling down", "/toolhub proxy run"),
    ("x", "/toolhub bin"),
    ("x", "/power"),
    ("x", "/search gold price"),
    ("x", "/searchdeep gold price"),
    ("x", "/task"),
    ("x", "/mission"),
    ("← prev: /status errors 2\nnext → /status errors 4",
     "/status errors"),
    ("partner failures (2) — see the ledger", "/status"),
    ("x", "/providers"),
    ("x", "/model"),
    ("x", "/impossible"),
    ("x", "/book"),
    ("← prev: /wisdom read work 1\nnext → /wisdom read work 3",
     "/wisdom read work 2"),
    ("x", "/glog deleted"),
    ("x", "/glog"),
    ("Traceback (most recent call last)", "/py print(1)"),
    ("x", "/emoji cat"),
    ("x", "/music jazz"),
    ("x", "/vision describe pic.jpg"),
    ("x", "/video watch abc"),
    ("x", "/video brief abc"),
    ("  12-06 13:52 tag gold price today", "/searchhist"),
    ("x", "/research gold"),
    ("x", "/workflow run abc"),
    ("x", "/workflow show abc"),
    ("x", "/macro foo"),
    ("mock projects:\n· proj1\n· proj2", "/mock project list"),
    ("  ● ada [en] \n  ● bob [en] ", "/voice list"),
    ("x", "/voice use ada"),
    ("x", "/wisdom ask what is gold"),
    ("x", "/anime"),
    ("x", "/camwall"),
    ("x", "/tempmail"),
    ("x", "/workspace"),
)


def _all_authored_keyboards():
    """Every keyboard the builders can author, as (source, keyboard)."""
    from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for
    from nomorals.social.chat.hub import keyboard_for_screen
    from nomorals.social.chat.personal_commands import (
        PERSONAL_HELP_CATEGORIES,
    )
    from nomorals.social.chat.tgbot_buttons import (
        PERSONAL_KIND_BUTTONS,
        buttons_for_text,
        personal_buttons_for,
        public_menu_keyboard,
    )

    out: list[tuple[str, object]] = []
    # per-kind strips (the table)
    for kind, strip in PERSONAL_KIND_BUTTONS.items():
        rows = [[pair for pair in strip[i:i + 2]]
                for i in range(0, len(strip), 2)]
        out.append((f"PERSONAL_KIND_BUTTONS[{kind}]", rows))
    # hub screens
    for screen in ("hub", "help", "proxy", "proxy_result",
                   "proxy_cooldown", "bin", "bin_result"):
        out.append((f"hub:{screen}", keyboard_for_screen(screen)))
    # content patterns
    for text in _BUTTONS_FOR_TEXT_SAMPLES:
        out.append((f"buttons_for_text:{text[:30]!r}",
                    buttons_for_text(text)))
    # bespoke personal branches
    for text, origin in _PERSONAL_SAMPLES:
        out.append((f"personal_buttons_for:{origin}",
                    personal_buttons_for(text, origin)))
    # help categories + public reply-keyboard cells
    out.append(("PERSONAL_HELP_CATEGORIES",
                [list(PERSONAL_HELP_CATEGORIES)]))
    out.append(("public_menu_keyboard",
                [[(cell, cell) for cell in row]
                 for row in public_menu_keyboard()]))
    # adaptive kind handlers
    out.append(("adaptive:pulse", adaptive_buttons_for(
        output_kind="pulse",
        payload={"proposals": ["abc123", "def456"]})))
    out.append(("adaptive:pulse_stories", adaptive_buttons_for(
        output_kind="pulse_stories",
        payload={"batch": "b1", "page": 1, "pages": 3})))
    out.append(("adaptive:scheduled:memory", adaptive_buttons_for(
        output_kind="scheduled",
        payload={"job": "memory-consolidation", "ok": True})))
    out.append(("adaptive:scheduled:failed", adaptive_buttons_for(
        output_kind="scheduled",
        payload={"job": "nightly", "ok": False})))
    out.append(("adaptive:search", adaptive_buttons_for(
        output_kind="search", payload={"query": "gold price"})))
    out.append(("adaptive:game:declared", adaptive_buttons_for(
        output_kind="game",
        payload={"actions": [("Upgrade", "skill upgrade x"),
                             ("Cast", "skill cast x")]})))
    out.append(("adaptive:memory", adaptive_buttons_for(
        output_kind="memory")))
    out.append(("adaptive:music-ask", adaptive_buttons_for(
        output_kind="music-ask")))
    return out


def _iter_buttons(keyboard):
    if not keyboard:
        return
    for row in keyboard:
        for item in row or ():
            if isinstance(item, dict):
                yield item.get("label", ""), item.get("data", "")
            elif hasattr(item, "to_legacy"):
                yield item.to_legacy()
            else:
                label, data = item
                yield label, data


class AllButtonsCarryColorTests(unittest.TestCase):
    def test_every_authored_callback_has_a_real_style(self):
        """No authored button goes out plain: every callback derives
        a real Telegram style (primary / success / danger)."""
        missing: list[str] = []
        for source, keyboard in _all_authored_keyboards():
            for label, data in _iter_buttons(keyboard):
                if str(data or "").startswith(("http://", "https://")):
                    continue  # URL buttons carry no callback style
                style = button_style(str(data))
                if style not in BUTTON_STYLES:
                    missing.append(f"{source}: {label!r} -> {data!r}")
        self.assertEqual(missing, [],
                         "buttons with no real style:\n" + "\n".join(missing))

    def test_every_authored_button_gets_style_on_the_wire(self):
        """The adapter's wire form carries the style too — the
        derivation is not lost between builder and send."""
        from nomorals.social.chat.telegram import TelegramBotAdapter

        adapter = TelegramBotAdapter(token="test-token")
        missing: list[str] = []
        for source, keyboard in _all_authored_keyboards():
            for label, data in _iter_buttons(keyboard):
                if str(data or "").startswith(("http://", "https://")):
                    continue
                btn = adapter._button_from_item((label, data))
                if btn.get("style") not in BUTTON_STYLES:
                    missing.append(
                        f"{source}: {label!r} -> {data!r} => {btn!r}")
        self.assertEqual(missing, [],
                         "buttons with no wire style:\n" + "\n".join(missing))

    def test_all_errors_is_red(self):
        """All errors is an error — red (danger), never blue."""
        self.assertEqual(button_style("status errors"), "danger")
        self.assertEqual(button_style("status errors 2"), "danger")
        self.assertEqual(button_style("status errors 4"), "danger")

    def test_error_and_destructive_verbs_are_red(self):
        for data in ("power off", "game quit", "tempmail forget",
                     "forget it", "research deny latest", "deny abc",
                     "delete it", "ban them", "kick them",
                     "checkpoints failed", "status failures"):
            self.assertEqual(button_style(data), "danger", data)

    def test_go_verbs_are_green(self):
        for data in ("game join", "quit confirm", "research approve latest",
                     "approve abc", "title set gladiator", "keys set x",
                     "voice use ada", "emoji make cat", "proxy refresh",
                     "proxy test", "schedule run nightly", "play pick abc 1",
                     "game rematch", "search again"):
            self.assertEqual(button_style(data), "success", data)

    def test_info_and_navigation_verbs_are_blue(self):
        for data in ("power status", "status", "help", "game stats",
                     "game leaderboard", "play pause", "play next",
                     "recall", "memories", "novel read story",
                     "novel continue story", "wisdom read work 2",
                     "checkpoints", "toolhub", "toolhub proxy",
                     "list", "game profile", "game shop"):
            self.assertEqual(button_style(data), "primary", data)

    def test_unknown_callback_defaults_to_blue_not_plain(self):
        """A real button whose verb matches nothing is navigation by
        default — blue, never the plain app default. Only an empty
        payload (no button at all) stays unstyled."""
        self.assertEqual(button_style("checkpoints"), "primary")
        self.assertEqual(button_style("some future command"), "primary")
        self.assertEqual(button_style(""), "")
        self.assertEqual(button_style("   "), "")

    def test_no_authored_label_wears_an_emoji_circle(self):
        """Color comes from the platform style only — the rejected
        🟢🔴🔵🟡 markers never come back (domain icons stay)."""
        bad: list[str] = []
        for source, keyboard in _all_authored_keyboards():
            for label, _data in _iter_buttons(keyboard):
                if any(m in str(label) for m in _TONE_MARKERS):
                    bad.append(f"{source}: {label!r}")
        self.assertEqual(bad, [],
                         "labels with tone markers:\n" + "\n".join(bad))

    def test_only_three_styles_exist_no_yellow_no_purple(self):
        """Yellow and purple do not exist (owner follow-up,
        2026-12-06 ~13:57 MST; live Bot API docs: ``style`` is
        exactly one of danger / success / primary — no HEX/RGB/CSS,
        no yellow, no purple, and it is not a Premium thing). No
        callback, however worded, may ever yield another style."""
        corpus = [data for _src, kb in _all_authored_keyboards()
                  for _label, data in _iter_buttons(kb)]
        corpus += ["yellow", "purple", "gold", "orange", "pink",
                   "yellow button", "purple rain", "#FFCC00",
                   "rgb(255, 0, 0)", "status yellow", "errors purple"]
        bad = [(data, button_style(data)) for data in corpus
               if button_style(data) not in BUTTON_STYLES
               and button_style(data) != ""]
        self.assertEqual(bad, [],
                         "non-existent styles:\n" + "\n".join(map(str, bad)))
        # the tables themselves only ever name the three real styles
        from nomorals.social.chat.design import _BUTTON_STYLE_FOR_TONE

        self.assertEqual(set(_BUTTON_STYLE_FOR_TONE.values()),
                         set(BUTTON_STYLES))


def _capturing_adapter():
    """A real TelegramBotAdapter whose _api records the request."""
    from nomorals.social.chat.base import ChatKind, ChatRef
    from nomorals.social.chat.telegram import TelegramBotAdapter

    adapter = TelegramBotAdapter(token="test-token")
    posted: list[dict] = []

    def _api(method: str, **params):
        posted.append({"method": method, **params})
        return {"ok": True, "result": {"message_id": 1}}

    adapter._api = _api  # type: ignore[method-assign]
    chat = ChatRef(platform="telegram-bot", chat_id="42",
                   kind=ChatKind.DM)
    return adapter, chat, posted


class InlineBeatsReplyKeyboardTests(unittest.TestCase):
    """Buttons that belong to the message JOIN the message: an
    inline keyboard attaches to the bubble (a tap works behind the
    scenes, nothing is sent); a reply keyboard sits at the bottom
    of the screen above the input field (a tap sends its text).
    The message's own buttons go out inline (owner order,
    2026-12-06 ~13:57 MST) — a reply keyboard never strips them."""

    def test_explicit_buttons_beat_a_reply_keyboard(self):
        adapter, chat, posted = _capturing_adapter()
        adapter.send(
            chat, "status card",
            buttons=[[("⚡ Power status", "power status"),
                      ("⚠️ All errors", "status errors")]],
            reply_keyboard=[["/help", "/search"]])
        self.assertEqual(len(posted), 1)
        markup = posted[0].get("reply_markup") or {}
        self.assertIn("inline_keyboard", markup)
        self.assertNotIn("keyboard", markup)
        rows = markup["inline_keyboard"]
        self.assertEqual(rows[0][0]["text"], "⚡ Power status")
        self.assertEqual(rows[0][0]["style"], "primary")
        self.assertEqual(rows[0][1]["text"], "⚠️ All errors")
        self.assertEqual(rows[0][1]["style"], "danger")

    def test_derived_status_buttons_beat_a_reply_keyboard(self):
        adapter, chat, posted = _capturing_adapter()
        adapter.owner_only = True  # type: ignore[attr-defined]
        adapter._last_command = {"42": "/status"}
        adapter._last_inbound_was_command = {"42": True}
        adapter.send(chat, "partner failures (2) — see the ledger",
                     reply_keyboard=[["/help"]])
        self.assertEqual(len(posted), 1)
        markup = posted[0].get("reply_markup") or {}
        self.assertIn("inline_keyboard", markup)
        self.assertNotIn("keyboard", markup)
        labels = [b["text"] for row in markup["inline_keyboard"]
                  for b in row]
        self.assertIn("⚠️ All errors", labels)

    def test_reply_keyboard_alone_still_renders(self):
        adapter, chat, posted = _capturing_adapter()
        adapter.send(chat, "pick a move",
                     reply_keyboard=[["attack", "defend"]])
        self.assertEqual(len(posted), 1)
        markup = posted[0].get("reply_markup") or {}
        self.assertIn("keyboard", markup)
        self.assertNotIn("inline_keyboard", markup)

    def test_remove_verb_still_wins_over_buttons(self):
        adapter, chat, posted = _capturing_adapter()
        adapter.send(
            chat, "grid retired",
            buttons=[[("📊 Status", "status")]],
            reply_keyboard=[])
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0].get("reply_markup"),
                         {"remove_keyboard": True})


if __name__ == "__main__":
    unittest.main()
