"""Contextual buttons + the shared style layer (step 2/3 of the
inline-buttons wide work).

Covers:

* (a) every adaptive kind earns buttons whose targets reference
  the displayed item's id/kind — no generic-only strips — with
  the payload threaded by the publisher or derived from the
  displayed title;
* (b) every pushed screen has a Back/Home path;
* (c) the style layer renders per family on Telegram and WhatsApp
  formats without breaking buttons (and plain chat stays plain);
* the Notifier's producer-kind map covers every kind that reaches
  ``Notifier.publish`` (only the scheduler's raw "message" kind
  is unmapped, by design);
* the personal strips for a finance symbol / mission id are
  contextual, while the bare origins keep their pinned strips.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.social.chat.adaptive_buttons import (
    OUTPUT_KINDS,
    adaptive_buttons_for,
)
from nomorals.social.chat.control import CONTROL_COMMANDS
from nomorals.social.chat.output_style import (
    FAMILIES,
    FONT_STYLES,
    divider_for,
    format_system_output,
    header_for,
    is_system_kind,
    style_text,
)
from nomorals.social.chat.tgbot_buttons import (
    check_callback_data,
    personal_buttons_for,
)

_ROUTABLE_FIRST_WORDS = set(CONTROL_COMMANDS) | {"remember", "searchdeep"}

_MISSION_ID = "01M9GBPDBBCTFRH6736B0EWCSX"


def _callbacks(keyboard):
    out = []
    for row in keyboard or []:
        for item in row:
            if isinstance(item, dict):
                out.append((item.get("text", ""), item.get("callback_data", "")))
            else:
                out.append((item[0], item[1]))
    return out


def _datas(keyboard):
    return [cb for _label, cb in _callbacks(keyboard)]


# Representative payloads: the item each kind's screen displays.
PAYLOADS = {
    "briefing": {"briefing_id": "b-2026-12-10", "date": "2026-12-10"},
    "watcher": {"watcher_id": "wabcdef123456",
                "watcher_name": "price-watch", "severity": "urgent"},
    "proposal": {"proposal_id": "upg_01JFXABCDEF1234567890ABCD",
                 "decided": False},
    "commitment": {},
    "mission": {"mission_id": _MISSION_ID, "mission_name": "build x",
                "status": "stalled"},
    "finance": {"symbol": "BTC", "alert_kind": "price_above"},
    "health": {},
    "research": {"topic": "arena fairness", "domain": "tech"},
    "trading": {"symbol": "ETH"},
    "system": {},
    "partner": {},
    "media": {"slug": "my-vampire-system"},
    "monitor": {"target": "https://example.com"},
    "task": {},
    "workflow": {"workflow_id": "wf-123", "workflow_name": "nightly"},
    "travel": {},
    "update": {},
    "pulse": {"proposals": ["p1"]},
    "pulse_stories": {"batch": "b1", "page": 1, "pages": 3},
    "scheduled": {"job": "memory-consolidation", "ok": False},
    "search": {"query": "arena stats"},
    "game": {},
    "memory": {},
    "motivation": {},
    "music-ask": {},
}


class ContextualButtonsTests(unittest.TestCase):
    def test_every_kind_earns_contextual_buttons(self):
        """Each kind's strip references the displayed item (or its
        family's own views) — never a generic-only strip — with
        routable, in-budget callbacks."""
        for kind in sorted(OUTPUT_KINDS):
            if kind in ("command", "tool"):
                continue
            kb = adaptive_buttons_for(
                output_kind=kind, payload=PAYLOADS.get(kind),
                text="🏁 slots — final" if kind == "game" else "")
            self.assertIsNotNone(kb, f"{kind} earned no keyboard")
            pairs = _callbacks(kb)
            self.assertTrue(pairs, f"{kind} keyboard is empty")
            for label, cb in pairs:
                self.assertTrue(label.strip(), f"{kind} blank label")
                first = cb.split()[0]
                self.assertIn(first, _ROUTABLE_FIRST_WORDS,
                              f"{kind}: {cb!r} is not routable")
                check_callback_data(cb)

    def test_mission_buttons_act_on_that_mission(self):
        kb = adaptive_buttons_for(
            output_kind="mission", payload=PAYLOADS["mission"])
        datas = _datas(kb)
        self.assertIn(f"mission status {_MISSION_ID}", datas)
        self.assertIn(f"mission results {_MISSION_ID}", datas)
        # Stalled -> Resume (not Pause, not another mission).
        self.assertIn(f"mission resume {_MISSION_ID}", datas)
        self.assertNotIn(f"mission pause {_MISSION_ID}", datas)
        # A failed mission retries; a live one pauses.
        failed = adaptive_buttons_for(
            output_kind="mission",
            payload={"mission_id": _MISSION_ID, "status": "failed"})
        self.assertIn(f"mission retry {_MISSION_ID}", _datas(failed))
        live = adaptive_buttons_for(
            output_kind="mission",
            payload={"mission_id": _MISSION_ID, "status": "running"})
        self.assertIn(f"mission pause {_MISSION_ID}", _datas(live))
        # No id -> the family's list/status, never a guessed id.
        bare = adaptive_buttons_for(output_kind="mission", payload={})
        self.assertEqual(sorted(_datas(bare)),
                         ["menu", "mission list", "mission status"])

    def test_finance_buttons_open_that_asset(self):
        kb = adaptive_buttons_for(
            output_kind="finance", payload=PAYLOADS["finance"])
        datas = _datas(kb)
        self.assertIn("finance quote BTC", datas)
        self.assertIn("finance signal BTC", datas)
        self.assertIn("alert", datas)
        # A budget target is a category, not an asset: no Quote.
        budget = adaptive_buttons_for(
            output_kind="finance",
            payload={"symbol": "food", "alert_kind": "budget_pct"})
        self.assertNotIn("finance quote food", _datas(budget))
        self.assertIn("alert", _datas(budget))

    def test_watcher_buttons_recall_that_watcher(self):
        kb = adaptive_buttons_for(
            output_kind="watcher", payload=PAYLOADS["watcher"])
        datas = _datas(kb)
        self.assertIn("recall price-watch", datas)
        self.assertIn("schedule list", datas)
        # A live hit earns Pause for THAT watcher id.
        self.assertIn("watcher pause wabcdef123456", datas)

    def test_watcher_paused_notice_resumes_that_watcher(self):
        kb = adaptive_buttons_for(
            output_kind="watcher",
            payload={**PAYLOADS["watcher"], "notice": "paused"})
        datas = _datas(kb)
        self.assertIn("watcher resume wabcdef123456", datas)
        self.assertNotIn("watcher pause wabcdef123456", datas)

    def test_briefing_buttons_open_and_mark_read_that_briefing(self):
        kb = adaptive_buttons_for(
            output_kind="briefing", payload=PAYLOADS["briefing"])
        datas = _datas(kb)
        self.assertIn("briefing open 2026-12-10", datas)
        self.assertIn("briefing read 2026-12-10", datas)
        self.assertIn("menu", datas)
        bare = adaptive_buttons_for(output_kind="briefing", payload={})
        self.assertIn("news", _datas(bare))
        self.assertIn("digest", _datas(bare))

    def test_health_buttons_open_that_metric(self):
        cases = {
            "sleep_debt": "health ask sleep",
            "hrv_decline": "health ask hrv",
            "activity_drop": "health ask activity",
            "mood_drop": "health patterns",
        }
        for metric, expected in cases.items():
            with self.subTest(metric=metric):
                kb = adaptive_buttons_for(
                    output_kind="health", payload={"metric": metric})
                datas = _datas(kb)
                self.assertIn(expected, datas)
                self.assertIn("health readiness", datas)
                self.assertIn("menu", datas)
        bare = adaptive_buttons_for(output_kind="health", payload={})
        self.assertEqual(sorted(_datas(bare)),
                         ["health", "health readiness", "menu"])

    def test_proposal_buttons_decide_that_proposal(self):
        pid = "upg_01JFXABCDEF1234567890ABCD"
        kb = adaptive_buttons_for(
            output_kind="proposal", payload=PAYLOADS["proposal"])
        datas = _datas(kb)
        self.assertIn(f"proposals show {pid}", datas)
        self.assertIn(f"approve {pid}", datas)
        self.assertIn(f"deny {pid}", datas)
        decided = adaptive_buttons_for(
            output_kind="proposal",
            payload={"proposal_id": pid, "decided": True})
        self.assertNotIn(f"approve {pid}", _datas(decided))
        self.assertIn(f"proposals show {pid}", _datas(decided))
        bare = adaptive_buttons_for(output_kind="proposal", payload={})
        self.assertIn("proposals", _datas(bare))

    def test_commitment_buttons_open_the_due_list(self):
        kb = adaptive_buttons_for(
            output_kind="commitment", payload=PAYLOADS["commitment"])
        datas = _datas(kb)
        self.assertIn("commitments due", datas)
        self.assertIn("status", datas)
        self.assertIn("menu", datas)

    def test_media_buttons_read_that_story(self):
        kb = adaptive_buttons_for(
            output_kind="media", payload=PAYLOADS["media"])
        datas = _datas(kb)
        self.assertIn("novel read my-vampire-system", datas)
        self.assertIn("novel continue my-vampire-system", datas)
        bare = adaptive_buttons_for(output_kind="media", payload={})
        self.assertIn("book", _datas(bare))

    def test_research_buttons_deepen_that_topic(self):
        kb = adaptive_buttons_for(
            output_kind="research", payload=PAYLOADS["research"])
        datas = _datas(kb)
        self.assertIn("searchdeep arena fairness", datas)
        self.assertIn("remember arena fairness", datas)

    def test_workflow_buttons_run_that_workflow(self):
        kb = adaptive_buttons_for(
            output_kind="workflow", payload=PAYLOADS["workflow"])
        datas = _datas(kb)
        self.assertIn("workflow run wf-123", datas)
        self.assertIn("workflow status wf-123", datas)

    def test_trading_buttons_open_that_symbol_or_game(self):
        kb = adaptive_buttons_for(
            output_kind="trading", payload={"symbol": "SOL"})
        self.assertIn("finance quote SOL", _datas(kb))
        kb = adaptive_buttons_for(
            output_kind="trading", payload={"game": "poker"})
        self.assertIn("game list", _datas(kb))

    def test_game_family_fallback_never_ships_buttonless(self):
        kb = adaptive_buttons_for(output_kind="game", payload={},
                                  text="nothing matches any pattern")
        self.assertIsNotNone(kb)
        self.assertIn("game list", _datas(kb))
        self.assertIn("game leaderboard", _datas(kb))
        arena = adaptive_buttons_for(
            output_kind="game", payload={"game": "arena"},
            text="nothing matches any pattern")
        self.assertIn("arena", _datas(arena))
        self.assertIn("proposals", _datas(arena))

    def test_pulse_and_search_keep_their_item(self):
        kb = adaptive_buttons_for(
            output_kind="pulse", payload={"proposals": ["p9"]})
        datas = _datas(kb)
        self.assertIn("proposals show p9", datas)
        self.assertIn("approve p9", datas)
        self.assertIn("deny p9", datas)
        kb = adaptive_buttons_for(
            output_kind="search", payload={"query": "arena stats"})
        datas = _datas(kb)
        self.assertIn("searchdeep arena stats", datas)
        self.assertIn("remember arena stats", datas)


class HomePathTests(unittest.TestCase):
    def test_every_pushed_screen_has_home(self):
        """No tap strands the user: every adaptive kind (except
        the by-design buttonless command/tool) carries Home."""
        for kind in sorted(OUTPUT_KINDS):
            if kind in ("command", "tool"):
                kb = adaptive_buttons_for(output_kind=kind, payload={})
                self.assertIsNone(kb, f"{kind} should stay buttonless")
                continue
            kb = adaptive_buttons_for(
                output_kind=kind, payload=PAYLOADS.get(kind),
                text="🏁 slots — final" if kind == "game" else "")
            self.assertIsNotNone(kb, f"{kind} earned no keyboard")
            self.assertIn("menu", _datas(kb),
                          f"{kind} has no Home path")

    def test_home_is_last_and_routable(self):
        kb = adaptive_buttons_for(
            output_kind="briefing", payload=PAYLOADS["briefing"])
        pairs = _callbacks(kb)
        self.assertEqual(pairs[-1], ("🏠 Home", "menu"))
        check_callback_data("menu")


class NotifierCoverageTests(unittest.TestCase):
    def test_every_producer_kind_maps_to_a_keyboard(self):
        from nomorals.agents.notifier import _KIND_OUTPUT_KINDS

        # The full producer-kind census: every kind that reaches
        # Notifier.publish maps to a family that earns a strip.
        for producer in (
                "motivation", "pulse", "briefing", "watcher", "mission",
                "missions", "finance", "price_alert", "finance_digest",
                "health", "health-drift", "research", "paper_feed",
                "trading", "marketdesk", "betdesk", "pumpdesk",
                "system", "partner", "media", "novel",
                "wisdom-practice", "offer_change", "job", "schedule",
                "monitor", "task", "workflow", "trial", "update",
                "game", "arena_researcher", "browser-takeover",
                "digest", "news", "weekly_review", "breach_watch",
                "swarm-board", "training", "immune", "av_sweep",
                "offline-sync", "visual_idle", "render", "watchtower",
                "flight_track", "airports_refresh",
                "price_history", "backup", "inbox", "delegation",
                "geofence", "ops", "presence_watch", "triage",
                "trigger", "captcha", "commitment",
                "upgrade_proposal"):
            self.assertIn(producer, _KIND_OUTPUT_KINDS,
                          f"producer {producer} is unmapped")
            kind = _KIND_OUTPUT_KINDS[producer]
            self.assertIn(kind, OUTPUT_KINDS,
                          f"producer {producer} maps to unknown {kind}")
            payload = dict(PAYLOADS.get(kind) or {})
            if kind == "scheduled":
                payload = {"job": "memory-consolidation", "ok": False}
            kb = adaptive_buttons_for(
                output_kind=kind, payload=payload or None,
                text="🏁 slots — final" if kind == "game" else "")
            self.assertIsNotNone(
                kb, f"producer {producer} (kind {kind}) earned no keyboard")

    def test_derive_push_meta_from_title(self):
        from nomorals.agents.notifier import _derive_push_meta

        meta = _derive_push_meta(
            "price_alert", "finance", "🔔 BTC above 90,000")
        self.assertEqual(meta, {"symbol": "BTC",
                                "alert_kind": "price_above"})
        meta = _derive_push_meta(
            "price_alert", "finance", "🔔 BTC→NGN crosses 1,500")
        self.assertEqual(meta["symbol"], "BTC")
        self.assertEqual(meta["alert_kind"], "fx_rate")
        # A budget category is not a symbol.
        meta = _derive_push_meta(
            "price_alert", "finance", "🔔 food budget hits 80%")
        self.assertEqual(meta, {"alert_kind": "budget_pct"})
        meta = _derive_push_meta(
            "research", "research",
            "research (tech/devon) score 0.82: arena fairness")
        self.assertEqual(meta, {"topic": "arena fairness"})
        meta = _derive_push_meta("arena_researcher", "game", "whatever")
        self.assertEqual(meta, {"game": "arena"})
        self.assertIsNone(
            _derive_push_meta("monitor", "monitor", "change: x"))

    def test_deliver_end_to_end_price_alert(self):
        """A price-alert push arrives with Quote/Signal for its
        symbol and a styled frame — derived from the title alone."""
        from nomorals.agents.notifier import Notifier

        sent = []

        class _GW:
            def status(self):
                return {"telegram": {"running_in_session": True}}

            def send(self, platform, chat, text, buttons=None):
                sent.append({"platform": platform, "text": text,
                             "buttons": buttons})
                return SimpleNamespace(ok=True, message_id="m1")

        partner = SimpleNamespace(owner_chats="telegram:123")
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=_GW())
        out = n._deliver("price_alert", "🔔 BTC above 90,000",
                         "BTC is now 91,000.50")
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn("finance quote BTC", datas)
        self.assertIn("finance signal BTC", datas)
        self.assertIn("menu", datas)
        # The style layer framed it: family header + divider + body.
        self.assertIn("BTC is now 91,000.50", sent[0]["text"])
        self.assertIn("💰", sent[0]["text"])
        self.assertIn("✦", sent[0]["text"])  # the house divider
        self.assertTrue(out.attempts)

    def test_deliver_end_to_end_mission_meta(self):
        from nomorals.agents.notifier import Notifier

        sent = []

        class _GW:
            def status(self):
                return {"telegram": {"running_in_session": True}}

            def send(self, platform, chat, text, buttons=None):
                sent.append({"text": text, "buttons": buttons})
                return SimpleNamespace(ok=True, message_id="m1")

        partner = SimpleNamespace(owner_chats="telegram:123")
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=_GW())
        n._deliver("mission", "mission stalled [blocked]: build x",
                   "status text",
                   output_kind="mission",
                   output_meta={"mission_id": _MISSION_ID,
                                "mission_name": "build x",
                                "status": "stalled"})
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn(f"mission resume {_MISSION_ID}", datas)
        self.assertIn("menu", datas)


class StyleLayerTests(unittest.TestCase):
    def test_every_family_renders_on_both_platforms(self):
        for kind in sorted(FAMILIES):
            for platform in ("telegram", "telegram-bot", "whatsapp",
                             "neutral", None):
                out = format_system_output(
                    kind, f"title for {kind}", "body text here",
                    platform=platform)
                self.assertIn("body text here", out,
                              f"{kind}/{platform} dropped the body")
                self.assertIn(f"title for {kind}", out,
                              f"{kind}/{platform} dropped the title")
                # No markup anywhere: the frame is Unicode + plain
                # text, so it cannot break a send or its buttons.
                self.assertNotIn("<b>", out)
                self.assertNotIn("<i>", out)
                self.assertNotIn("**", out)

    def test_whatsapp_divider_is_plain(self):
        div = divider_for("finance", "whatsapp")
        self.assertNotIn("<", div)
        self.assertNotIn("✦", div)
        self.assertIn("─", div)
        tg = divider_for("finance", "telegram")
        self.assertIn("✦", tg)

    def test_header_is_family_styled(self):
        head = header_for("finance", "BTC above 90,000", "telegram")
        self.assertIn("BTC above 90,000", head)
        # The family label wears a Unicode font, not plain caps.
        self.assertNotIn("FINANCE", head)
        self.assertTrue(any(ord(c) > 0x1000 for c in head),
                        "header carries no styled glyphs")

    def test_font_styles_are_distinct_and_safe(self):
        rendered = {s: style_text("Finance", s) for s in FONT_STYLES}
        self.assertEqual(len(set(rendered.values())), len(FONT_STYLES),
                         "two font styles render identically")
        self.assertEqual(style_text("Finance", "not-a-style"), "Finance")
        self.assertEqual(style_text("", "bold"), "")

    def test_plain_chat_stays_plain(self):
        out = format_system_output("chat", "hi", "hello")
        self.assertEqual(out, "hi\nhello")
        self.assertFalse(is_system_kind("chat"))
        self.assertFalse(is_system_kind(None))
        self.assertFalse(is_system_kind("command"))
        self.assertTrue(is_system_kind("finance"))
        # Unknown kinds and empty input never raise.
        self.assertEqual(format_system_output(None, "", ""), "")
        self.assertEqual(format_system_output("nope", "t", "b"), "t\nb")

    def test_style_never_breaks_buttons(self):
        """Styling is text-only: the keyboard derivation is
        untouched by the art layer."""
        kb = adaptive_buttons_for(
            output_kind="finance", payload={"symbol": "BTC"})
        datas = _datas(kb)
        self.assertIn("finance quote BTC", datas)
        out = format_system_output("finance", "t", "b", "whatsapp")
        self.assertIn("b", out)


class PersonalContextualTests(unittest.TestCase):
    def test_finance_symbol_origin_is_contextual(self):
        kb = personal_buttons_for("", last_command="/finance quote BTC")
        datas = _datas(kb)
        self.assertIn("finance quote BTC", datas)
        self.assertIn("finance signal BTC", datas)
        self.assertIn("alert", datas)
        self.assertIn("menu", datas)
        # Bare /finance keeps its strip.
        bare = personal_buttons_for("", last_command="/finance")
        self.assertEqual(_datas(bare), ["finance", "status"])

    def test_mission_id_origin_is_contextual(self):
        kb = personal_buttons_for(
            "mission is paused", last_command=f"/mission status {_MISSION_ID}")
        datas = _datas(kb)
        self.assertIn(f"mission status {_MISSION_ID}", datas)
        self.assertIn(f"mission results {_MISSION_ID}", datas)
        self.assertIn(f"mission resume {_MISSION_ID}", datas)
        self.assertIn("menu", datas)
        # Bare /mission keeps its pinned strip.
        bare = personal_buttons_for("", last_command="/mission")
        self.assertEqual(_datas(bare), ["mission status", "mission list"])


if __name__ == "__main__":
    unittest.main()
