"""Slice 16 — social sweep: silent-verb fixes + liveliness deepening.

* The five self-referential test seams in
  ``agents/partner/runtime_system.py`` (``_ticket_relay_store``,
  ``_triage_store``, ``_triage_suggest``, ``_wiki_store``,
  ``_datasci_workspace``) read ``getattr(self, name)`` inside the
  method of the same name — with no test override installed the
  bound method itself was the "injection", so a bare ``/datasci``,
  ``/wiki``, ``/triage`` or ``/ticket`` recursed to RecursionError
  and chat got no reply at all (live probe, slice 16).
* Real community events never paid the earn table's ``event_host`` /
  ``event_attend`` rows, so the welcome chain's "Show Up" step
  could only complete via a party, never via ``/cgroup event``.
* The liveliness league (new, ``community/liveliness.py``) ranks
  groups across one season from the signals the system already
  records — no new season system, no parallel balances.
"""
from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

from test_artifact_command import _FakeTools, _msg, _RecordingGateway

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.community import liveliness as league_mod
from nomorals.community.events import EventStore
from nomorals.community.group_economy import (
    EARN_TABLE,
    QUESTS,
    GroupEconomy,
    current_season,
    season_key,
)
from nomorals.community.group_growth import evaluate_welcome_chain
from nomorals.community.groups import GroupStore, control_cgroup
from nomorals.core.config import load_settings
from nomorals.social import drafts as drafts_mod
from nomorals.social.drafts import DraftQueue

_OWNER_ID = "5478650254"


# ── rig (the test_board_button_taps shape, self-contained) ────────────

class _Rig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-slice16-")
        self.db_path = str(Path(self.tmp.name) / "drafts.db")
        settings = load_settings(overrides={
            "home": self.tmp.name,
            "partner.platforms": "local",
            "chat.local_enabled": "true",
            "partner.owner_chats": _OWNER_ID,
            "partner.owner_sender_ids": _OWNER_ID,
        })
        self.context = build_context(settings, with_executor=False,
                                     with_tools=False)

        class _Router:
            def chat(self, *a: Any, **k: Any) -> Any:
                raise AssertionError("test must not call the model")

        self.context.router = _Router()
        self.context.tools = _FakeTools()
        self.runtime = PartnerRuntime(self.context,
                                      gateway=_RecordingGateway())
        self._patcher = mock.patch.object(
            drafts_mod, "DraftQueue",
            lambda *a, **k: DraftQueue(db_path=self.db_path))
        self._patcher.start()

    def tearDown(self) -> None:
        self._patcher.stop()
        with contextlib.suppress(Exception):
            self.runtime.stop()
        self.context.close()
        self.tmp.cleanup()

    def _run(self, text: str, chat_key: str = "telegram:999") -> str:
        reply = self.runtime.handle_control(
            text, chat_key,
            message=_msg(text, chat_key=chat_key, owner=True))
        return reply.text if hasattr(reply, "text") else str(reply)


def _ctx_with_community_dir(root: Path) -> Any:
    return SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(root),
                                 workspace_dir=str(root)))


# ── the five self-referential seams ───────────────────────────────────

class SeamRecursionTests(_Rig):
    """Bare verbs that used to die with RecursionError now answer."""

    def test_datasci_answers_without_override(self) -> None:
        reply = self._run("/datasci")
        self.assertIn("no datasets loaded yet", reply)
        self.assertNotIn("bug on my end", reply)

    def test_wiki_answers_without_override(self) -> None:
        reply = self._run("/wiki")
        self.assertIn("wiki is empty", reply)

    def test_triage_answers_without_override(self) -> None:
        reply = self._run("/triage")
        self.assertIn("no repos tracked", reply)

    def test_ticket_answers_without_override(self) -> None:
        reply = self._run("/ticket")
        self.assertIn("No tickets on record yet", reply)

    def test_injected_seam_still_wins(self) -> None:
        """The test seam still works: an instance attribute wins."""
        from nomorals.datasci import DataWorkspace

        ws = DataWorkspace(Path(self.tmp.name) / "datasci")
        self.runtime._datasci_workspace = lambda: ws
        reply = self._run("/datasci")
        self.assertIn("no datasets loaded yet", reply)


# ── events pay the earn table ─────────────────────────────────────────

class EventPayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-slice16-ev-")
        root = Path(self.tmp.name)
        self.econ = GroupEconomy(data_dir=root / "group_economy")
        self.store = EventStore(
            data_dir=root / "events",
            activity_hook=self._hook)
        self.group = "telegram:777"
        for member in ("host", "alice", "bob"):
            self.assertTrue(self.econ.verify_member(self.group, member))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _hook(self, group_id: str, member: str, kind: str) -> bool:
        return self.econ.record_activity(group_id, member, kind) is not None

    def _past_event(self) -> Any:
        ev = self.store.create_event(
            self.group, "Game night", time.time() - 3600,
            created_by="host")
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertTrue(self.store.rsvp(ev.id, "alice", "yes"))
        self.assertTrue(self.store.rsvp(ev.id, "bob", "yes"))
        return ev

    def test_summary_pays_host_and_attendees(self) -> None:
        ev = self._past_event()
        saved = self.store.post_event_summary(ev.id, "great night")
        self.assertIsNotNone(saved)
        payout = self.store.pay_attendance(ev.id)
        assert payout is not None
        self.assertEqual(payout["host_paid"], ["host"])
        self.assertEqual(payout["attendees_paid"], ["alice", "bob"])
        self.assertEqual(payout["failed"], [])
        self.assertEqual(self.econ.balance(self.group, "host"),
                         EARN_TABLE["event_host"])
        self.assertEqual(self.econ.balance(self.group, "alice"),
                         EARN_TABLE["event_attend"])
        self.assertEqual(self.econ.balance(self.group, "bob"),
                         EARN_TABLE["event_attend"])

    def test_payout_is_idempotent_per_member(self) -> None:
        ev = self._past_event()
        first = self.store.pay_attendance(ev.id)
        second = self.store.pay_attendance(ev.id)
        assert first is not None and second is not None
        self.assertEqual(second["host_paid"], [])
        self.assertEqual(second["attendees_paid"], [])
        self.assertEqual(self.econ.balance(self.group, "host"),
                         EARN_TABLE["event_host"])

    def test_partial_failure_retries_only_the_missed(self) -> None:
        calls: list[str] = []

        def flaky(group_id: str, member: str, kind: str) -> bool:
            calls.append(member)
            if member == "alice" and calls.count("alice") == 1:
                return False
            return self._hook(group_id, member, kind)

        store = EventStore(data_dir=Path(self.tmp.name) / "events2",
                           activity_hook=flaky)
        ev = store.create_event(self.group, "Game night",
                                time.time() - 3600, created_by="host")
        assert ev is not None
        store.rsvp(ev.id, "alice", "yes")
        store.rsvp(ev.id, "bob", "yes")
        first = store.pay_attendance(ev.id)
        assert first is not None
        self.assertEqual(first["failed"], ["alice"])
        second = store.pay_attendance(ev.id)
        assert second is not None
        self.assertEqual(second["attendees_paid"], ["alice"])
        self.assertEqual(second["failed"], [])
        self.assertEqual(self.econ.balance(self.group, "alice"),
                         EARN_TABLE["event_attend"])
        # Host + bob were paid once, not twice.
        self.assertEqual(self.econ.balance(self.group, "host"),
                         EARN_TABLE["event_host"])
        self.assertEqual(self.econ.balance(self.group, "bob"),
                         EARN_TABLE["event_attend"])

    def test_no_hook_reports_honestly(self) -> None:
        store = EventStore(data_dir=Path(self.tmp.name) / "events3")
        ev = store.create_event(self.group, "Game night",
                                time.time() - 3600, created_by="host")
        assert ev is not None
        store.rsvp(ev.id, "alice", "yes")
        payout = store.pay_attendance(ev.id)
        assert payout is not None
        self.assertEqual(payout["reason"], "no economy hook wired")
        self.assertEqual(payout["host_paid"], [])
        self.assertEqual(self.econ.balance(self.group, "host"), 0)

    def test_close_verb_pays_and_reports(self) -> None:
        from nomorals.community import events as events_mod

        ctx = _ctx_with_community_dir(Path(self.tmp.name))
        ev = self.store.create_event(self.group, "Game night",
                                     time.time() - 3600,
                                     created_by="host")
        assert ev is not None
        self.store.rsvp(ev.id, "alice", "yes")
        reply = events_mod.control(f"event close {ev.id} great night",
                                   ctx, None, "host", "host")
        self.assertIn("closed", reply)
        self.assertIn("+40 sparks", reply)
        self.assertIn("+10 sparks", reply)
        self.assertEqual(self.econ.balance(self.group, "host"),
                         EARN_TABLE["event_host"])
        self.assertEqual(self.econ.balance(self.group, "alice"),
                         EARN_TABLE["event_attend"])

    def test_welcome_show_up_completes_via_event(self) -> None:
        ev = self._past_event()
        self.store.pay_attendance(ev.id)
        rows = self.econ.activities(self.group)
        chain = evaluate_welcome_chain(rows, "alice", joined_ts=0.0)
        show_up = next(s for s in chain if s["id"] == "show_up")
        self.assertTrue(show_up["complete"])
        # Claimable is still False: the chain is sequential and
        # alice hasn't done the earlier steps (say_hello first) —
        # the step is complete, just locked behind them.
        self.assertTrue(show_up["locked"])
        self.assertFalse(show_up["claimable"])


# ── the liveliness league ─────────────────────────────────────────────

class LeagueScoreTests(unittest.TestCase):
    def test_score_counts_only_the_season(self) -> None:
        season = "2026-Q4"
        start, end = league_mod.season_bounds(season)
        mid = start + (end - start) / 2
        before = start - 1000
        acts = [
            {"member": "a", "kind": "message", "ts": mid},
            {"member": "a", "kind": "message", "ts": mid},
            {"member": "b", "kind": "message", "ts": mid},
            {"member": "a", "kind": "event_attend", "ts": mid},
            {"member": "a", "kind": "message", "ts": before},
        ]
        ev_in = SimpleNamespace(starts_at=mid)
        ev_out = SimpleNamespace(starts_at=before)
        row = league_mod.score_group(
            group_id="g1", activities=acts, ledger=[],
            events=[ev_in, ev_out], parties=[], joins=[mid, before],
            season=season, now=end - 1)
        w = league_mod.LEAGUE_POINTS
        expect = (3 * w["message"] + 2 * w["active_member"]
                  + 1 * w["event_attend"] + 1 * w["event_held"]
                  + 1 * w["join"])
        self.assertEqual(row["points"], expect)
        self.assertEqual(row["breakdown"]["messages"], 3)
        self.assertEqual(row["breakdown"]["events_held"], 1)
        self.assertEqual(row["breakdown"]["joins"], 1)

    def test_quests_count_from_ledger_refs(self) -> None:
        season = "2026-Q4"
        start, end = league_mod.season_bounds(season)
        mid = start + (end - start) / 2
        quest_id = next(iter(QUESTS))
        entry = SimpleNamespace(ref=quest_id, amount=10,
                                season=season, ts=mid)
        other = SimpleNamespace(ref="activity: message", amount=5,
                                season=season, ts=mid)
        row = league_mod.score_group(
            group_id="g1", activities=[], ledger=[entry, other],
            events=[], parties=[], joins=[], season=season, now=end - 1)
        self.assertEqual(row["breakdown"]["quests"], 1)
        self.assertEqual(row["points"],
                         league_mod.LEAGUE_POINTS["quest"])

    def test_season_bounds_are_quarters(self) -> None:
        start, end = league_mod.season_bounds("2026-Q4")
        self.assertEqual(time.gmtime(start).tm_mon, 10)
        self.assertEqual(time.gmtime(end).tm_mon, 1)
        self.assertEqual(time.gmtime(end).tm_year, 2027)
        self.assertEqual(season_key(start + 100), "2026-Q4")

    def test_custom_weights_flow_through(self) -> None:
        season = "2026-Q4"
        start, end = league_mod.season_bounds(season)
        mid = start + (end - start) / 2
        acts = [{"member": "a", "kind": "message", "ts": mid}]
        plain = league_mod.score_group(
            group_id="g1", activities=acts, ledger=[], events=[],
            parties=[], joins=[], season=season, now=end - 1)
        heavy = league_mod.score_group(
            group_id="g1", activities=acts, ledger=[], events=[],
            parties=[], joins=[], season=season, now=end - 1,
            weights={"message": 10})
        self.assertEqual(plain["points"],
                         league_mod.LEAGUE_POINTS["message"]
                         + league_mod.LEAGUE_POINTS["active_member"])
        self.assertEqual(heavy["points"], 10
                         + league_mod.LEAGUE_POINTS["active_member"])


class LeagueBoardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-slice16-lg-")
        self.root = Path(self.tmp.name)
        self.ctx = _ctx_with_community_dir(self.root)
        self.econ = GroupEconomy(data_dir=self.root / "group_economy")
        self.gstore = GroupStore(data_dir=self.root / "themed_groups")
        self.estore = EventStore(data_dir=self.root / "events")
        self.season = current_season()
        start, end = league_mod.season_bounds(self.season)
        self.mid = start + (end - start) / 2
        for gid, name in (("g-alpha", "Alpha"), ("g-beta", "Beta")):
            g = self.gstore.create_group(name, "chat",
                                         created_by="owner")
            assert g is not None
            # create_group ids are generated; rename via the store's
            # own record by re-saving with the wanted id.
            groups = self.gstore.list_groups()
            target = next(x for x in groups if x.name == name)
            target.id = gid
            self.gstore._save_groups(groups)
            for member in ("m1", "m2"):
                self.econ.verify_member(gid, member)
            self.econ.record_activity(gid, "m1", "message",
                                      now=self.mid)
            self.econ.record_activity(gid, "m2", "message",
                                      now=self.mid)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_standings_rank_by_points(self) -> None:
        # Beta holds an event this season; Alpha does not.
        ev = self.estore.create_event(
            "g-beta", "Beta night", self.mid - 3600, created_by="m1")
        assert ev is not None
        league = league_mod.LivelinessLeague(self.ctx)
        rows = league.standings(self.season, now=self.mid + 7200)
        self.assertEqual([r["group_id"] for r in rows],
                         ["g-beta", "g-alpha"])
        self.assertEqual(rows[0]["rank"], 1)
        self.assertGreater(rows[0]["points"], rows[1]["points"])
        self.assertEqual(rows[0]["breakdown"]["events_held"], 1)

    def test_movement_against_previous_season(self) -> None:
        league = league_mod.LivelinessLeague(self.ctx)
        prev = league.previous_season(self.season)
        league.save_standings(prev, [
            {"group_id": "g-alpha", "season": prev, "points": 100,
             "breakdown": {}, "rank": 1, "name": "Alpha"},
            {"group_id": "g-beta", "season": prev, "points": 50,
             "breakdown": {}, "rank": 2, "name": "Beta"},
        ])
        # Beta overtakes Alpha this season via an event.
        ev = self.estore.create_event(
            "g-beta", "Beta night", self.mid - 3600, created_by="m1")
        assert ev is not None
        rows = league.standings(self.season, now=self.mid + 7200)
        beta = next(r for r in rows if r["group_id"] == "g-beta")
        alpha = next(r for r in rows if r["group_id"] == "g-alpha")
        self.assertEqual(beta["rank"], 1)
        self.assertTrue(beta["movement"].startswith("▲"))
        self.assertTrue(alpha["movement"].startswith("▼"))

    def test_history_names_past_winners(self) -> None:
        league = league_mod.LivelinessLeague(self.ctx)
        prev = league.previous_season(self.season)
        league.save_standings(prev, [
            {"group_id": "g-alpha", "season": prev, "points": 100,
             "breakdown": {}, "rank": 1, "name": "Alpha"},
        ])
        hist = league.history()
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["season"], prev)
        self.assertEqual(hist[0]["winner"], "Alpha")

    def test_cgroup_league_verb(self) -> None:
        reply = control_cgroup("league", self.ctx, None, "owner", "owner")
        self.assertIn("Liveliness league", reply)
        self.assertIn("Alpha", reply)
        self.assertIn("Beta", reply)

    def test_cgroup_league_history_empty(self) -> None:
        reply = control_cgroup("league history", self.ctx, None,
                               "owner", "owner")
        self.assertIn("no past seasons yet", reply)

    def test_cgroup_league_bad_season(self) -> None:
        reply = control_cgroup("league someday", self.ctx, None,
                               "owner", "owner")
        self.assertIn("Usage: /cgroup league", reply)


if __name__ == "__main__":
    unittest.main()
