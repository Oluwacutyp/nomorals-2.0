"""Live unlock expires everywhere — no persisted/hand-edited arming.

Fakes only: no broker, no network, no real money. Live stays held:
these tests prove refusal paths, never a live fill.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nomorals.finance.trading_desk import (
    DeskError, TradingDesk, _details_are_demo,
)


class _FakeConnector:
    def __init__(self, demo=False):
        self._demo = demo
        self.opened = []

    def get_account_details(self):
        return {"settings": {"trade_mode": "demo" if self._demo else "real"}}

    def get_snapshot(self):
        return {"account_state": {"balance": 10000.0, "equity": 10000.0,
                                  "currency": "USD"}, "positions": []}

    def get_candles(self, instrument, timeframe="H1", **kw):
        return [{"close": 2650.0}]

    def open_position(self, *args, **kw):
        self.opened.append((args, kw))
        return {"id": "ex1", "status": "filled"}


class _NoStore:
    """Bare desk: unified store unavailable, never live."""

    def is_live(self):
        return False

    def status(self):
        return {"live": False, "store": "none"}

    def grant(self, confirm, by=""):
        raise ValueError("no live-unlock store available")

    def revoke(self, reason=""):
        return {"live": False, "revoked": True}


class LiveUnlockExpiryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.state = self.home / "trading_desk.json"
        self.journal = self.home / "journal.jsonl"
        self.clock = [1_700_000_000.0]
        self.connector = _FakeConnector(demo=False)

    def desk(self):
        return TradingDesk(
            self.connector, mode="live",
            journal_path=self.journal, state_path=self.state,
            now=lambda: self.clock[0], unlock_store=_NoStore())

    def assert_locked(self, desk):
        with self.assertRaises(DeskError) as cm:
            desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                           entry=2650.0, confirmed=True)
        self.assertIn("locked", str(cm.exception))
        self.assertEqual(self.connector.opened, [])

    def test_hand_edited_state_never_arms(self):
        self.state.write_text(json.dumps(
            {"policy": {"live_unlocked": True}, "paper_positions": []}))
        desk = self.desk()
        self.assertFalse(desk.policy.live_unlocked)
        self.assertFalse(desk.live_status()["live"])
        self.assert_locked(desk)

    def test_bare_grant_not_persisted_and_restart_relocks(self):
        desk = self.desk()
        out = desk.unlock_live("I understand the risks")
        self.assertTrue(out["ok"])
        self.assertTrue(desk.live_status()["live"])  # status agrees
        saved = json.loads(self.state.read_text())
        self.assertNotIn("live_unlocked", saved["policy"])
        restarted = self.desk()
        self.assertFalse(restarted.live_status()["live"])
        self.assert_locked(restarted)

    def test_bare_grant_expires_at_ttl(self):
        desk = self.desk()
        desk.unlock_live("I understand the risks")
        self.clock[0] += 24 * 3600 + 1
        self.assertFalse(desk.live_status()["live"])
        self.assertFalse(desk.live_status()["policy_live_unlocked"])
        self.assert_locked(desk)

    def test_revoke_clears_desk_flag(self):
        desk = self.desk()
        desk.unlock_live("I understand the risks")
        desk.revoke_live("test")
        self.assertFalse(desk.live_status()["live"])
        self.assert_locked(desk)

    def test_contradictory_demo_evidence_refused(self):
        self.assertTrue(_details_are_demo({"trade_mode": "demo"}))
        self.assertFalse(_details_are_demo(
            {"trade_mode": "real", "demo": True}))
        self.assertFalse(_details_are_demo(
            {"settings": {"trade_mode": "demo"}, "is_demo": False}))
        self.assertFalse(_details_are_demo({"trade_mode": "real"}))
        self.assertFalse(_details_are_demo(None))


if __name__ == "__main__":
    unittest.main()
