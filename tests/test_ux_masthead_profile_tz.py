"""Masthead profile timezone threading (masthead2).

Broken: menu_masthead_facts accepted a profile zone (masthead1)
but runtime never passed one, so every live menu greeted in
NM_OWNER_TZ/server-local even after /profile switch to a person
in another zone. Fixed: PartnerRuntime._masthead_timezone_name
resolves explicit message-meta zone > active per-chat profile
zone > None (env/local chain), invalid zones skipped, never
raises; threaded into all seven beacon_home menu sites.
"""
from __future__ import annotations

import sqlite3
import unittest
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.profiles.service import ProfileService


class _Db:
    """The db surface chat_profile uses: execute + query_one."""

    def __init__(self):
        self._conn = sqlite3.connect(":memory:")
        self._conn.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        self._conn.execute(sql, params)
        self._conn.commit()

    def query_one(self, sql, params=()):
        row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None


def _runtime(home, db):
    settings = SimpleNamespace(home=home, home_path=home)
    context = SimpleNamespace(settings=settings, db=db, home=home)
    return SimpleNamespace(context=context, settings=settings)


def _resolve(fake_self, meta=None, chat_key="telegram:1"):
    message = SimpleNamespace(meta=meta or {})
    return PartnerRuntime._masthead_timezone_name(
        fake_self, message, chat_key)


class MastheadProfileTimezoneTests(unittest.TestCase):
    def test_active_profile_zone_threads_to_masthead(self):
        with TemporaryDirectory() as home:
            db = _Db()
            service = ProfileService(
                context=SimpleNamespace(
                    settings=SimpleNamespace(home=home), db=db))
            service.update_profile("owner", timezone="Africa/Lagos")
            fake = _runtime(home, db)
            # Owner default profile zone.
            self.assertEqual(_resolve(fake), "Africa/Lagos")
            # Switched chat greets in that person's zone.
            ada = service.create_profile(
                "Ada", timezone="America/Denver")
            service.switch("telegram:1", ada.id)
            self.assertEqual(_resolve(fake), "America/Denver")
            # Another chat is untouched by the switch.
            self.assertEqual(
                _resolve(fake, chat_key="telegram:2"),
                "Africa/Lagos")

    def test_meta_zone_wins_and_garbage_meta_falls_through(self):
        with TemporaryDirectory() as home:
            db = _Db()
            service = ProfileService(
                context=SimpleNamespace(
                    settings=SimpleNamespace(home=home), db=db))
            service.update_profile("owner", timezone="Africa/Lagos")
            fake = _runtime(home, db)
            self.assertEqual(
                _resolve(fake, {"timezone_name": "Asia/Tokyo"}),
                "Asia/Tokyo")
            self.assertEqual(
                _resolve(fake, {"tz": "Europe/London"}),
                "Europe/London")
            # Garbage/non-string meta never masks the profile zone.
            self.assertEqual(
                _resolve(fake, {"timezone_name": "Nowhere/Fake"}),
                "Africa/Lagos")
            self.assertEqual(
                _resolve(fake, {"timezone": 123, "tz": "  "}),
                "Africa/Lagos")

    def test_no_profile_zone_is_none_for_env_chain(self):
        with TemporaryDirectory() as home:
            fake = _runtime(home, _Db())
            self.assertIsNone(_resolve(fake))
            self.assertIsNone(_resolve(fake, chat_key=""))

    def test_unreadable_context_never_raises(self):
        with TemporaryDirectory() as home:
            # Home under a regular file: profile state unreadable,
            # resolver still answers (None) instead of raising
            # into the menu render.
            blocker = f"{home}/blocker"
            with open(blocker, "w", encoding="utf-8") as fh:
                fh.write("x")
            fake = _runtime(f"{blocker}/home", _Db())
            self.assertIsNone(_resolve(fake))


if __name__ == "__main__":
    unittest.main()
