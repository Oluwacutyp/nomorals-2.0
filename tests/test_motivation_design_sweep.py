"""Motivation + all-surfaces design sweep (owner report 2026-12-07).

Failing-first pins for the sweep's defects, each named at the step
where it breaks:

* motivation never runs — an empty Teachings pool returns ok=True and
  delivers nothing, silently (the scheduler journals ok=1, nothing
  pages); and the net mix floor prefers news whenever the trailing
  week's net serves are < 2, which on a rarely-serving box is always,
  so news is the default, not the exception;
* motivation gets no buttons — the push passes no output_kind, no
  adaptive kind exists, no personal-kind entry exists, and
  "motivation" is not a routable control command, so no strip can
  name a real next action;
* stamps on some surfaces lack bold — job-report Docs carry the plain
  ASCII stamp, which suppresses the bold boundary stamp; the PNG
  feature cards draw no stamp at all;
* fonts missing across surfaces — the push kinds, the owner-named
  kinds and the buttoned kinds have no SURFACE_FONTS entry, and every
  unmapped kind shares one DEFAULT treatment;
* refusals wear the games font — frame_refusal uses the generic
  header() instead of the surface's own.
"""

from __future__ import annotations

import os
import random
import shutil
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import nomorals.agents.motivation as mot
from nomorals.agents.teachings import TeachingsLedger
from nomorals.storage.db import Database

LAGOS = ZoneInfo("Africa/Lagos")


def _ts(year, month, day, hour, minute=0) -> float:
    return datetime(year, month, day, hour, minute,
                    tzinfo=LAGOS).timestamp()


def _ctx(test: unittest.TestCase, **over: object) -> SimpleNamespace:
    tmp = tempfile.mkdtemp(prefix="sweep-")
    test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    db = Database(os.path.join(tmp, "test.db"))
    db.migrate()
    partner = SimpleNamespace(
        owner_chats="telegram-bot:111", proactive_enabled=True,
        proactive_briefing=True, proactive_watchers=True,
        quiet_start=22, quiet_end=8, timezone="UTC")
    settings = SimpleNamespace(
        workspace_dir=tmp, partner=partner,
        resolve=lambda rel: os.path.join(tmp, rel))
    ctx = SimpleNamespace(db=db, settings=settings, extras={})
    for key, val in over.items():
        setattr(ctx, key, val)
    return ctx


def _item(*, theme="discipline", source_type="wisdom",
          ref="meditations", label="Meditations — WisdomKeeper",
          passage="The impediment to action advances action; "
                  "what stands in the way becomes the way.",
          tradition="", title="Meditations") -> dict:
    return {
        "id": f"teach_{ref}_{abs(hash(passage)) % 10**8}",
        "kind": "teaching", "title": title, "body": "", "theme": theme,
        "tradition": tradition, "weight": 1.0,
        "source": {"type": source_type, "ref": ref, "label": label,
                   "passage": passage},
        "created_at": _ts(2026, 12, 7, 7, 0), "served": [],
    }


#: Surfaces the sweep gives their own font identity: every notifier
#: push kind, every owner-named kind, every buttoned non-game kind
#: that renders a designed reply. (morning_pulse is an alias of pulse,
#: not its own entry.)
NEW_SURFACES = (
    # ── notifier push kinds ──
    "motivation", "briefing", "pulse", "pulse_stories", "digest",
    "weekly_review", "price_alert", "paper_feed", "breach_watch",
    "av_sweep", "visual_idle", "trial", "render", "message",
    "schedule",
    # ── owner-named kinds ──
    "qcard", "quote", "news", "drafts", "apps", "trade", "playbooks",
    "health", "notify",
    # ── buttoned non-game kinds ──
    "anime", "checkmail", "checksms", "data", "evolve", "forget",
    "genres", "memories", "macro", "novel", "osint", "proxy", "swarm",
    "video", "vnumber", "toolhub", "power", "searchdeep", "model",
    "impossible", "book", "vision", "research", "glog", "play",
)


class MixFloorTests(unittest.TestCase):
    def test_sparse_week_does_not_prefer_net(self):
        """A week with no motivation serves is sparse: the net floor
        must not fire, so the Library leads. (On a rarely-serving box
        net_serves is always < 2, so the old floor made news the
        default, not the exception.)"""
        ctx = _ctx(self)
        ledger = TeachingsLedger(ctx)
        now = _ts(2026, 12, 7, 7, 0)
        wisdom = _item(theme="courage", ref="seneca",
                       passage="A wisdom passage on courage stocked "
                               "fresh from the Library today.")
        web = _item(theme="courage", source_type="web",
                    ref="https://example.test/courage",
                    label="A hunted piece on courage",
                    passage="A web passage on courage stocked fresh "
                            "from the live net today.")
        ledger._store_candidates([wisdom, web], now)
        picked = ledger.pick(surface="motivation-morning", now=now,
                             rng=random.Random(7))
        self.assertIsNotNone(picked)
        self.assertEqual(picked["source"]["type"], "wisdom")

    def test_active_week_still_prefers_net(self):
        """The variety intent survives: a week where motivation
        actually served (≥2 pieces) still owes net its floor."""
        ctx = _ctx(self)
        ledger = TeachingsLedger(ctx)
        now = _ts(2026, 12, 7, 7, 0)
        for i, theme in enumerate(("mortality", "money", "wonder")):
            ledger.mark_served(
                _item(theme=theme, ref=f"old-{i}",
                      passage=f"Earlier teaching {i} on {theme}, "
                              "served days ago this week."),
                "motivation-morning", now=now - 3 * 86400)
        wisdom = _item(theme="courage", ref="seneca",
                       passage="A wisdom passage on courage stocked "
                               "fresh from the Library today.")
        web = _item(theme="courage", source_type="web",
                    ref="https://example.test/courage",
                    label="A hunted piece on courage",
                    passage="A web passage on courage stocked fresh "
                            "from the live net today.")
        ledger._store_candidates([wisdom, web], now)
        picked = ledger.pick(surface="motivation-morning", now=now,
                             rng=random.Random(7))
        self.assertIsNotNone(picked)
        self.assertEqual(picked["source"]["type"], "web")


class EmptyPoolTests(unittest.TestCase):
    def test_empty_pool_is_a_loud_failure(self):
        """An empty pool is a failed run, not a silent success: the
        scheduler must journal ok=0 (a {"ok": False} tool value raises
        _DeclaredFailure), with the per-feed counts naming why."""
        ctx = _ctx(self)
        # the pool is empty by construction: stock() stocks nothing
        # (the fresh-box shape — Library unstocked, news backlog
        # empty, repetition store empty); no slow producer ever runs.
        orig_stock = TeachingsLedger.stock
        TeachingsLedger.stock = lambda self, **kw: {  # noqa: ARG005
            "library": 0, "net": 0, "memory": 0, "pool": 0}
        self.addCleanup(setattr, TeachingsLedger, "stock", orig_stock)
        now = _ts(2026, 12, 7, 7, 5)
        res = mot.run_motivation(ctx, "morning", now=now,
                                 rng=random.Random(3))
        self.assertFalse(res["ok"], res)
        self.assertFalse(res["delivered"], res)
        self.assertEqual(res.get("reason"),
                         "no material in the ledger yet", res)
        self.assertEqual(res.get("stocked"),
                         {"library": 0, "net": 0, "memory": 0,
                          "pool": 0}, res)


class MotivationButtonsTests(unittest.TestCase):
    def _recording_gateway(self, test):
        from nomorals.social.chat.base import ChatAdapter, SendResult
        from nomorals.social.chat.gateway import ChatGateway

        class _Rec(ChatAdapter):
            def __init__(self, name):
                super().__init__()
                self.name = name
                self.calls = []
                self.files = []

            def run(self, handler):  # pragma: no cover - unused
                pass

            def send(self, chat, text, **kw):
                self.calls.append((text, dict(kw)))
                return SendResult(ok=True, platform=self.name,
                                  message_id="m1")

            def send_media(self, chat, media, **kw):
                # the gateway's send_file routes here (adapter
                # send_media), not to a send_file verb
                self.files.append(
                    (str(media.path),
                     {"caption": kw.get("caption", ""),
                      "buttons": kw.get("buttons")}))
                return SendResult(ok=True, platform=self.name,
                                  message_id="m2")

        adapter = _Rec("telegram-bot")
        gw = ChatGateway({"telegram-bot": adapter})
        test.addCleanup(setattr, mot, "_safe_backdrop",
                        mot._safe_backdrop)
        mot._safe_backdrop = lambda piece: None  # noqa: SLF001
        return gw, adapter

    def _news_ctx(self, test):
        ctx = _ctx(test)
        gw, adapter = self._recording_gateway(test)
        ctx.gateway = gw
        ctx.extras["gateway"] = gw
        orig_stock = TeachingsLedger.stock
        TeachingsLedger.stock = lambda self, **kw: {  # noqa: ARG005
            "library": 0, "net": 0, "memory": 0, "pool": 0}
        test.addCleanup(setattr, TeachingsLedger, "stock", orig_stock)
        ledger = TeachingsLedger(ctx)
        ledger._store_candidates([_item(
            source_type="news", ref="https://example.test/news1",
            label="DW", title="A news headline",
            passage="A news passage stocked from the backlog.")],
            _ts(2026, 12, 7, 7, 0))
        return ctx, adapter

    def test_motivation_push_carries_buttons(self):
        """The delivered push carries its strip — the buttons ride
        the notifier send, not just the card."""
        from nomorals.social.chat.tgbot_buttons import check_callback_data
        ctx, adapter = self._news_ctx(self)
        now = _ts(2026, 12, 7, 7, 5)
        res = mot.run_motivation(ctx, "morning", now=now,
                                 rng=random.Random(3))
        self.assertTrue(res["delivered"], res)
        self.assertEqual(len(adapter.calls), 1)
        _text, kw = adapter.calls[0]
        buttons = kw.get("buttons")
        self.assertTrue(buttons, kw)
        flat = [data for row in buttons for _label, data in row]
        self.assertIn("motivation now", flat)
        for data in flat:
            check_callback_data(data)  # inside the 47-byte budget

    def test_adaptive_motivation_buttons(self):
        from nomorals.social.chat.adaptive_buttons import OUTPUT_KINDS, adaptive_buttons_for

        self.assertIn("motivation", OUTPUT_KINDS)
        kb = adaptive_buttons_for(
            output_kind="motivation",
            payload={"window": "morning", "theme": "discipline"},
            text="")
        self.assertIsNotNone(kb)
        flat = [data for row in kb for _label, data in row]
        self.assertIn("motivation now", flat)
        self.assertIn("wisdom", flat)

    def test_motivation_in_manifest(self):
        from nomorals.social.chat.surface_manifest import surface_by_id

        surface = surface_by_id("adaptive-output")
        self.assertIn("motivation", surface.members)

    def test_personal_motivation_buttons(self):
        from nomorals.social.chat.tgbot_buttons import personal_buttons_for

        kb = personal_buttons_for("", "/motivation status")
        self.assertIsNotNone(kb)
        flat = [data for row in kb for _label, data in row]
        self.assertIn("motivation now", flat)

    def test_deliver_card_carries_buttons_and_stamp(self):
        from nomorals.social.chat.typography import STAMP_TEXT_STYLED
        ctx, adapter = self._news_ctx(self)
        path = os.path.join(ctx.settings.workspace_dir, "card.png")
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n")
        sent = mot._deliver_card(ctx, path, caption="🌅 Morning motivation")
        self.assertTrue(sent)
        self.assertEqual(len(adapter.files), 1)
        _path, kw = adapter.files[0]
        buttons = kw.get("buttons")
        self.assertTrue(buttons, kw)
        flat = [data for row in buttons for _label, data in row]
        self.assertIn("motivation now", flat)
        caption = kw.get("caption", "")
        # the bold stamp rides the caption as the styled line
        # (<i>…styled…</i>); the photo's caption carries it.
        self.assertIn(STAMP_TEXT_STYLED, caption, caption)


class MotivationCommandTests(unittest.TestCase):
    def test_motivation_parses_as_control(self):
        from nomorals.social.chat.control import parse_control

        for tail in ("status", "now", "history"):
            cmd = parse_control(f"/motivation {tail}")
            self.assertIsNotNone(cmd, tail)
            self.assertEqual(cmd.kind, "motivation", tail)

    def test_motivation_registered_everywhere(self):
        from nomorals.social.chat.control import (
            COMMAND_DETAILS,
            CONTROL_COMMANDS,
            LIST_GROUPS,
            LIST_ONELINERS,
        )

        self.assertIn("motivation", CONTROL_COMMANDS)
        details = COMMAND_DETAILS["motivation"]
        for field in ("what", "usage", "example"):
            self.assertTrue(str(details.get(field) or "").strip(), field)
        self.assertTrue(str(LIST_ONELINERS.get("motivation") or "")
                        .strip())
        slots = [name for name, _members in LIST_GROUPS
                 for name in [name] if "motivation" in _members]
        self.assertEqual(len(slots), 1, slots)


class StampTests(unittest.TestCase):
    def test_job_report_stamp_is_bold(self):
        """A job-report Doc's footer is the STYLED stamp — the plain
        ASCII footer used to suppress the bold boundary stamp (the
        detector recognises the legacy form as already-stamped)."""
        from nomorals.agents import job_reports as jr
        from nomorals.social.chat.present import Doc
        from nomorals.social.chat.typography import STAMP_TEXT_STYLED

        doc = jr._stamped(Doc(title="T"))
        self.assertEqual(doc.footer, STAMP_TEXT_STYLED)

    def test_feature_card_draws_stamp(self):
        """The motivation PNG card carries the stamp on the image —
        the product (2026-11-10) shipped stamp-less."""
        from nomorals.social.chat.makers import render_card_png

        _data, drawn = render_card_png(
            "motivation",
            [{"name": "Her library",
              "text": "The impediment to action advances action.",
              "title": "Morning motivation", "meta": "morning"}])
        regions = drawn.get("regions") or {}
        self.assertIn("stamp", regions, drawn)


class FontTests(unittest.TestCase):
    def test_new_surfaces_have_own_fonts(self):
        from nomorals.social.chat.design import SURFACE_FONTS
        from nomorals.social.chat.text_styles import apply_style, base_map

        seen: dict[tuple[str, ...], str] = {}
        for surface in NEW_SURFACES:
            self.assertIn(surface, SURFACE_FONTS, surface)
            fonts = SURFACE_FONTS[surface]
            self.assertEqual(len(fonts), 5, surface)
            self.assertNotIn(fonts, seen,
                             f"{surface} shares its treatment with "
                             f"{seen.get(fonts)}")
            seen[fonts] = surface
            for style in fonts:
                self.assertIsNotNone(
                    apply_style("Abc 123", style),
                    f"{surface} uses unresolvable style {style!r}")
            digits = base_map(fonts[3]) or {}
            missing = [d for d in "0123456789" if d not in digits]
            self.assertEqual(missing, [],
                             f"{surface} number style {fonts[3]!r} "
                             f"has no digits for {missing}")

    def test_unmapped_kind_gets_own_derived_fonts(self):
        """No two unmapped kinds share one treatment: the fallback is
        derived from the kind itself — never the settled map, never
        the old shared DEFAULT, stable per kind."""
        from nomorals.social.chat.design import DEFAULT_FONTS, SETTLED_FONTS, fonts_for
        from nomorals.social.chat.text_styles import apply_style, base_map

        a = fonts_for("balance")
        b = fonts_for("balances")
        self.assertEqual(fonts_for("balance"), a)  # stable
        self.assertNotEqual(a, DEFAULT_FONTS)
        self.assertNotEqual(a, SETTLED_FONTS)
        self.assertNotEqual(a, b)
        for style in a:
            self.assertIsNotNone(apply_style("Abc 123", style), style)
        digits = base_map(a[3]) or {}
        self.assertEqual([d for d in "0123456789" if d not in digits],
                         [])
        # no surface at all still falls back to the default
        self.assertEqual(fonts_for(""), DEFAULT_FONTS)

    def test_morning_pulse_alias(self):
        from nomorals.social.chat.design import DEFAULT_FONTS, fonts_for

        self.assertEqual(fonts_for("morning_pulse"),
                         fonts_for("pulse"))
        self.assertNotEqual(fonts_for("morning_pulse"), DEFAULT_FONTS)

    def test_frame_refusal_is_surface_aware(self):
        """A refusal wears its surface's own header — the generic
        header() put the games double-struck on every refusal."""
        from nomorals.social.chat.design import frame_refusal, surface_header

        framed = frame_refusal("first line\nsecond line", "status")
        self.assertTrue(
            framed.startswith(surface_header("status", "status")),
            framed)


if __name__ == "__main__":
    unittest.main()
