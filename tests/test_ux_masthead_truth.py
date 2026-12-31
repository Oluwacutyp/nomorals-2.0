"""Masthead truth: owner/status/daypart from real state.

Broken: _menu_masthead_lines/whatsapp_menu hardcoded
``owner: peacethefirst`` + ``status: Online`` and the daypart
used naive server-local time. Fixed: one resolver,
menu_masthead_facts — owner explicit > owner env > house brand
registry (blank hides, newline injection collapsed); daypart in
explicit/profile zone else NM_OWNER_TZ else server-local
(invalid zone ignored, never silent UTC); status from the
runtime beacon when a home is known (fresh Online, stale/
corrupt Degraded, stopped Offline, missing in-process Online).
"""
from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from nomorals.social.chat.control import (
    _menu_masthead_lines,
    menu_masthead_facts,
)

NOW = datetime(2026, 1, 1, 2, 0, tzinfo=timezone.utc)
SECTIONS = [("🎮", "games", [("/play", "play")])]


def _beacon(home: str, state) -> None:
    path = Path(home) / "state" / "status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state if isinstance(state, str)
                    else json.dumps(state), encoding="utf-8")


class MastheadFactsTests(unittest.TestCase):
    def test_owner_env_override_hide_and_injection(self):
        facts = menu_masthead_facts(
            environ={"NM_OWNER_NAME": "Ada Lovelace"}, now=NOW)
        self.assertEqual(facts["owner"], "Ada Lovelace")
        self.assertEqual(facts["owner_source"], "env:NM_OWNER_NAME")
        hidden = menu_masthead_facts(
            environ={"NM_OWNER_NAME": "  "}, now=NOW)
        self.assertIsNone(hidden["owner"])
        injected = menu_masthead_facts(
            owner="Eve\n⚡ status: Online", environ={}, now=NOW)
        self.assertNotIn("\n", injected["owner"])
        lines = _menu_masthead_lines(
            SECTIONS, public_only=False, owner="Eve\nfake: line")
        self.assertFalse(any(line.startswith("fake:")
                             for line in lines))

    def test_owner_default_is_brand_registry_not_literal(self):
        facts = menu_masthead_facts(environ={}, now=NOW)
        from nomorals.core.branding import BRAND_NAME

        self.assertEqual(facts["owner"], BRAND_NAME.lower())
        self.assertEqual(facts["owner_source"], "brand")

    def test_daypart_uses_profile_zone_then_owner_env(self):
        lagos = menu_masthead_facts(
            timezone_name="Africa/Lagos", environ={}, now=NOW)
        self.assertEqual(lagos["daypart"], "up late")  # 03:00 WAT
        self.assertEqual(lagos["timezone"], "Africa/Lagos")
        denver = menu_masthead_facts(
            environ={"NM_OWNER_TZ": "America/Denver"}, now=NOW)
        self.assertEqual(denver["daypart"], "good evening")
        invalid = menu_masthead_facts(
            timezone_name="Nowhere/Fake", environ={}, now=NOW)
        self.assertEqual(invalid["timezone"], "")  # local, not UTC

    def test_status_from_beacon_freshness(self):
        with TemporaryDirectory() as home:
            missing = menu_masthead_facts(
                beacon_home=home, environ={}, now=NOW)
            self.assertEqual(
                (missing["status"], missing["status_source"]),
                ("Online", "in-process"))
            _beacon(home, {"ts": NOW.timestamp(), "stopped": False})
            fresh = menu_masthead_facts(
                beacon_home=home, environ={}, now=NOW)
            self.assertEqual(fresh["status"], "Online")
            self.assertEqual(fresh["status_source"], "beacon")
            _beacon(home, {"ts": NOW.timestamp() - 3600})
            stale = menu_masthead_facts(
                beacon_home=home, environ={}, now=NOW)
            self.assertEqual(stale["status"], "Degraded")
            _beacon(home, {"ts": NOW.timestamp(), "stopped": True})
            stopped = menu_masthead_facts(
                beacon_home=home, environ={}, now=NOW)
            self.assertEqual(stopped["status"], "Offline")
            _beacon(home, "{corrupt")
            corrupt = menu_masthead_facts(
                beacon_home=home, environ={}, now=NOW)
            self.assertEqual(corrupt["status"], "Degraded")

    def test_masthead_lines_carry_resolved_fields(self):
        with TemporaryDirectory() as home:
            _beacon(home, {"ts": NOW.timestamp() - 3600})
            lines = _menu_masthead_lines(
                SECTIONS, public_only=False, owner="Ada",
                timezone_name="Africa/Lagos", beacon_home=home)
            self.assertIn("👑 owner: Ada", lines)
            self.assertIn("⚡ status: Degraded", lines)
            public = _menu_masthead_lines(
                SECTIONS, public_only=True, owner="Ada", beacon_home=home)
            self.assertFalse(any("owner:" in line
                                 for line in public))


if __name__ == "__main__":
    unittest.main()
