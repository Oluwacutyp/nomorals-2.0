"""Tagging gaps (lane-tagging-gaps): close the 4 GAP rows from the
tagging-general survey (SURVEY.md rows 12, 14, 21, 22).

- G1: celebration / quest / season notices carry their subject id —
  the season's champion, the quest's top contributor, the estate
  auction's winner, the police action's member — through the
  notices list as (text, user_id) pairs, and the runtime's notice
  drain tags the subject on the send.
- G2: conflict-feed "line" items (war declarations) carry the
  defending gang leader's id, and the feed drain tags them.
- G3: the play-download harvest tags the requester — the id rides
  the job labels + the restart ledger from the download call
  sites, and the harvest's failed / presumed-dead / late /
  restart-loss sends tag them in groups.
- G4: the voice-note long-transcript follow-up tags the requester
  in groups (and nobody in DMs).

Rigs are copied from the files that own them (named in the
comments): test_group_conflict.py (surface + seed + mode),
test_tagging_general.py (group mixin rig + fake gateway),
test_dupfix4_group.py (shared job registry), test_clonevoice.py
(bare voice mixin).
"""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.base import (
    ChatKind,
    ChatRef,
    SendResult,
)

KEY = "telegram-bot:-1001234567"
KEY2 = "telegram-bot:-1007654321"
MIDDAY_TS = 1767225600  # 2026-01-01 12:00 UTC, a Thursday
TG_UID = "777000111"
TG_NAME = "peace"
TG_USERNAME = "peacethefirst"
WA_JID = "2348012345678@s.whatsapp.net"


# ── surface rig (test_group_conflict.py) ─────────────────────────

def _surface(tmp_path, name="g.json"):
    from nomorals.social.chat.group_surface import (
        GroupStore,
        GroupSurface,
    )

    return GroupSurface(GroupStore(tmp_path / name).load())


def _mode(surface, key, mode, **over):
    cfg = dict(surface.store.settings(key)["conflict"])
    cfg["mode"] = mode
    cfg.update(over)
    surface.update_settings(key, conflict=cfg)


def _seed(surface, key, uid, amount, *, name=None):
    surface.handle_message(key, uid, username=f"u{uid}",
                           name=name or f"User {uid}",
                           text="hello group", ts=MIDDAY_TS)
    base = MIDDAY_TS
    remaining, step = amount, 0
    while remaining > 0:
        chunk = min(190, remaining)
        surface.game_award(key, uid, chunk, "ttt",
                           now=base - step * 8 * 86400)
        remaining -= chunk
        step += 1
    return surface.economy.balance(key, uid)


class _Rng:
    def __init__(self, value=0.0):
        self.value = value

    def random(self):
        return self.value

    def randint(self, a, b):
        return a

    def choice(self, seq):
        return seq[0]


# ── group mixin rig (test_tagging_general.py) ────────────────────

class _GroupAdapter:
    def admin_member(self, chat, user_id):
        return {"status": "administrator"}


def _group_rig():
    import tempfile
    from pathlib import Path

    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin
    from nomorals.social.chat.group_surface import (
        GroupStore,
        GroupSurface,
    )

    class _RT(RuntimeGroupMixin):
        def _group_adapter(self, platform):
            return _GroupAdapter()

        def _is_operator(self, message):
            return False

    rt = _RT()
    tmp = Path(tempfile.mkdtemp(prefix="tagging-gaps-"))
    surface = GroupSurface(GroupStore(tmp / "g.json").load())
    rt._group_surface_obj = surface
    rt.sent = []

    def _send(chat, text, **kw):
        rt.sent.append((str(text), kw))
        return SendResult(ok=True, platform=chat.platform,
                          message_id="7")

    rt._send = _send
    return rt, surface


def _group_msg(chat, *, sender_id=TG_UID, sender=TG_NAME,
               username=TG_USERNAME, text="/balance"):
    return SimpleNamespace(chat=chat, text=text, meta={},
                           sender=sender, sender_id=sender_id,
                           sender_username=username,
                           message_id="55", reply_to="")


# ── G1: celebration / quest / season notices ─────────────────────

class SeasonNoticeTests(unittest.TestCase):
    def test_season_notice_carries_champion_id(self):
        from nomorals.community.group_economy import season_key

        with tempfile.TemporaryDirectory() as tmp:
            surface = _surface(Path(tmp))
            surface.handle_message(KEY, "55", username="bola",
                                   name="Bola", text="hi")
            econ = surface.economy
            old = MIDDAY_TS - 40 * 7 * 86400
            econ.award(KEY, "55", 50, "old season work", now=old)
            extras = surface._extras(KEY)
            extras["season_seen"] = season_key(old)
            text, uid = surface.season_cycle(KEY, now=MIDDAY_TS)
            self.assertIn("champions", text)
            self.assertIn("Bola", text)
            self.assertEqual(uid, "55")

    def test_season_notice_without_champions_is_untagged(self):
        from nomorals.community.group_economy import season_key

        with tempfile.TemporaryDirectory() as tmp:
            surface = _surface(Path(tmp))
            surface.handle_message(KEY, "55", username="bola",
                                   name="Bola", text="hi")
            extras = surface._extras(KEY)
            extras["season_seen"] = season_key(
                MIDDAY_TS - 40 * 7 * 86400)
            # No awards in the old season: no podium, no subject.
            out = surface.season_cycle(KEY, now=MIDDAY_TS)
            self.assertIsNone(out)


class QuestNoticeTests(unittest.TestCase):
    def test_quest_notice_tags_top_contributor_not_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            surface = _surface(Path(tmp))
            surface.handle_message(KEY, "55", username="bola",
                                   name="Bola", text="hi")
            surface.handle_message(KEY, "77", username="crim",
                                   name="Crim", text="hi")
            econ = surface.economy
            now = MIDDAY_TS
            # Crim did the bulk of the week's messages; Bola only
            # a few — but Bola's message is the one that trips
            # the cycle. The notice celebrates Crim, not Bola.
            for _i in range(400):
                econ.record_activity(KEY, "77", "message", now=now)
            for _i in range(100):
                econ.record_activity(KEY, "55", "message", now=now)
            surface._extras(KEY)["quest_check_at"] = 0
            result = surface.handle_message(
                KEY, "55", username="bola", name="Bola",
                text="one more for the quest", message_id="q1",
                ts=now + 10)
            quest = [(t, u) for t, u in result["notices"]
                     if "group quest complete" in t]
            self.assertEqual(len(quest), 1, result["notices"])
            self.assertEqual(quest[0][1], "77")


class EstateNoticeTests(unittest.TestCase):
    def test_auction_notice_carries_winner_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            surface = _surface(Path(tmp))
            for uid, name in (("ada", "Ada"), ("bola", "Bola"),
                              ("chidi", "Chidi")):
                _seed(surface, KEY, uid, 1000, name=name)
            estate = surface.estate
            t0 = MIDDAY_TS
            # A property bought, auctioned, bid on, settled —
            # the settle lands on the estate cycle's notices.
            bought = estate.buy(KEY, "ada", "old_town", "room",
                                now=t0)
            pid = bought["property"]["id"]
            started = estate.start_auction(KEY, "ada", pid, 100, 1,
                                           now=t0)
            aid = started["auction"]
            assert estate.place_bid(KEY, "bola", aid, 150,
                                    now=t0 + 60)["ok"]
            assert estate.place_bid(KEY, "chidi", aid, 200,
                                    now=t0 + 180)["ok"]
            assert estate.place_bid(KEY, "bola", aid, 250,
                                    now=t0 + 300)["ok"]
            notices = surface.estate_cycle(
                KEY, now=t0 + 3600 + 200)
            won = [(t, u) for t, u in notices
                   if "auction settled" in t]
            self.assertEqual(len(won), 1, notices)
            self.assertEqual(won[0][1], "bola")


class PoliceNoticeTests(unittest.TestCase):
    def test_police_notice_carries_member_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            surface = _surface(Path(tmp))
            _mode(surface, KEY, "crime")
            _seed(surface, KEY, "66", 5000, name="Farmer")
            _seed(surface, KEY, "77", 60, name="Newbie")
            surface.deposit(KEY, "66", 1000)
            now = MIDDAY_TS
            for step in range(6):
                out = surface.crime_verb(KEY, "66", "77", "shoot",
                                         rng=_Rng(0.0),
                                         now=now + step * 601)
                assert out["ok"] and out["success"], out
            now = now + 6 * 601
            notices = surface.conflict_cycle(
                KEY, rng=_Rng(0.99), now=now)
            police = [(t, u) for t, u in notices if "🚔" in t]
            self.assertTrue(police, notices)
            self.assertEqual(police[0][1], "66")


class NoticeDrainTests(unittest.TestCase):
    def test_notice_drain_tags_subject(self):
        rt, surface = _group_rig()
        chat = ChatRef(platform="telegram-bot",
                       chat_id="-1001234567", kind=ChatKind.GROUP)
        msg = _group_msg(chat)
        rt._post_notices(surface, KEY, msg,
                         [("🎉 group quest complete: Loud Week — "
                           "+200 sparks to the treasury!", "77")])
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), "77")

    def test_notice_drain_without_subject_is_untagged(self):
        rt, surface = _group_rig()
        chat = ChatRef(platform="telegram-bot",
                       chat_id="-1001234567", kind=ChatKind.GROUP)
        msg = _group_msg(chat)
        rt._post_notices(surface, KEY, msg,
                         [("🏙️ a gang collects 10 sparks today.",
                           "")])
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), "")

    def test_silent_hours_hold_keeps_text_not_pair(self):
        # The (text, user_id) pair must never be stored as the
        # held text — the digest releases plain text, as the
        # welcome hold already does.
        from nomorals.community.group_economy import season_key

        with tempfile.TemporaryDirectory() as tmp:
            surface = _surface(Path(tmp))
            surface.update_settings(KEY, rhythm={
                "silent_enabled": True, "silent_start": "00:00",
                "silent_end": "23:59", "tz_offset_min": 0})
            surface.handle_message(KEY, "55", username="bola",
                                   name="Bola", text="hi")
            econ = surface.economy
            old = MIDDAY_TS - 40 * 7 * 86400
            econ.award(KEY, "55", 50, "old season work", now=old)
            surface._extras(KEY)["season_seen"] = season_key(old)
            result = surface.handle_message(
                KEY, "55", username="bola", name="Bola",
                text="quiet one", message_id="s1", ts=MIDDAY_TS)
            self.assertEqual(result["notices"], [])
            held = surface._extras(KEY).get("rhythm_held") or []
            season_held = [h for h in held
                           if "champions" in str(h.get("text") or "")]
            self.assertTrue(season_held, held)
            self.assertFalse(
                str(season_held[0]["text"]).startswith("("))


# ── G2: conflict-feed lines ──────────────────────────────────────

class ConflictLineTests(unittest.TestCase):
    def _gang(self, surface, key, leader, members, *, name, now):
        # test_group_gangs36.py's helper: create + join + return
        # the gang record.
        out = surface.gang_create(key, leader, name, "street",
                                  now=now)
        assert out["ok"], out
        for member in members:
            joined = surface.gang_join(key, member, name, now=now)
            assert joined["ok"], joined
        state = surface.conflict._load_state(key)
        return state["gangs"][out["gang"]["id"]]

    def _war_rig(self, tmp):
        surface = _surface(Path(tmp))
        _mode(surface, KEY, "warfare", war_round_s=60)
        _mode(surface, KEY2, "warfare", war_round_s=60)
        _seed(surface, KEY, "55", 5000)
        _seed(surface, KEY2, "88", 5000)
        self._gang(surface, KEY, "55", ["56", "57", "58", "59"],
                   name="Sea Wolves", now=MIDDAY_TS)
        self._gang(surface, KEY2, "88", ["89", "90", "91", "92"],
                   name="Stone Court", now=MIDDAY_TS)
        for key, leader in ((KEY, "55"), (KEY2, "88")):
            out = surface.conflict.gang_deposit(
                key, leader, 2000, now=MIDDAY_TS)
            assert out["ok"], out
        return surface

    def test_war_declaration_line_carries_defending_leader(self):
        with tempfile.TemporaryDirectory() as tmp:
            surface = self._war_rig(tmp)
            out = surface.war_declare_inter(KEY, "55", "Stone Court",
                                            now=MIDDAY_TS)
            assert out["ok"], out
            # The defending side's cycle is what queues the line.
            surface.conflict_cycle(KEY2, rng=_Rng(0.99),
                                   now=MIDDAY_TS + 1000)
            feed = surface._extras(KEY2).get("conflict_feed") or []
            lines = [i for i in feed if i.get("kind") == "line"]
            self.assertEqual(len(lines), 1, feed)
            self.assertEqual(lines[0].get("user_id"), "88")

    def test_conflict_line_feed_tags_subject(self):
        rt, surface = _group_rig()
        msg = _group_msg(
            ChatRef(platform="whatsapp",
                    chat_id="120363012345678", kind=ChatKind.GROUP),
            sender_id=WA_JID, sender="Peace", username="")
        surface._extras(KEY)["conflict_feed"] = [{
            "kind": "line", "user_id": WA_JID,
            "text": "⚔️ <b>Sea Wolves</b> has declared war on your "
                    "gang <b>Stone Court</b> — leadership answers "
                    "with /war accept or /war decline."}]
        rt._post_conflict_feed(surface, KEY, msg)
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), WA_JID)


# ── G3: play-download harvest ────────────────────────────────────

class _FakeAdapter:
    def __init__(self):
        self.edits = []

    def edit_message(self, chat, message_id, text, *, buttons=None,
                     parse_mode=""):
        self.edits.append((message_id, text, buttons))
        return SendResult(ok=True, platform=chat.platform,
                          message_id=message_id)


class _FakeGateway:
    def __init__(self, adapter, platform="telegram-bot"):
        self.adapters = {platform: adapter}
        self.sends = []
        self._n = 0

    def send(self, platform, chat, text, **kwargs):
        self._n += 1
        self.sends.append(SimpleNamespace(
            platform=platform, chat=chat, text=text, kwargs=kwargs))
        return SendResult(ok=True, platform=platform,
                          message_id=str(100 + self._n))

    def _adapter_for(self, platform):
        return self.adapters.get(platform)


class _MediaRig:
    """A bare RuntimeMediaMixin: gateway + in-memory db, no full
    runtime (test_clonevoice.py's shape)."""

    def __init__(self):
        from nomorals.agents.partner import runtime_media as rm
        from nomorals.storage.db import Database

        class H(rm.RuntimeMediaMixin):
            pass

        self.h = H()
        db = Database(":memory:")
        db.migrate()
        self.h.context = SimpleNamespace(db=db, extras={})
        self.gw = _FakeGateway(_FakeAdapter(), "telegram-bot")
        self.h.context.extras["gateway"] = self.gw
        self.h.gateway = self.gw
        self.chat = ChatRef(platform="telegram-bot",
                            chat_id="-1001234567", kind=ChatKind.GROUP)

    def wait_job(self, title, status, timeout=15.0):
        from nomorals.core.jobs import shared_registry

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for snap in shared_registry().list():
                labels = snap.get("labels") or {}
                if (labels.get("title") == title
                        and snap.get("status") == status):
                    return snap
            time.sleep(0.05)
        raise AssertionError(
            f"job {title!r} never reached {status}")


class HarvestTagTests(unittest.TestCase):
    def test_download_job_labels_carry_requester(self):
        from nomorals.agents.partner.runtime_media import (
            play_owner_var,
        )

        rig = _MediaRig()
        token = play_owner_var.set(TG_UID)
        title = "gaps-labels-t"
        try:
            rig.h._play_download_bg(
                rig.chat, "telegram-bot:-1001234567",
                "⏳ test track", lambda: ("", False), title=title)
        finally:
            play_owner_var.reset(token)
        snap = rig.wait_job(title, "done")
        self.assertEqual((snap.get("labels") or {}).get("requester"),
                         TG_UID)
        # Drain the undelivered job so it never leaks into a
        # later test in this process.
        rig.h._harvest_play_downloads(
            "telegram-bot:-1001234567", rig.chat)

    def test_harvest_failed_job_tags_requester(self):
        from nomorals.core.jobs import shared_registry

        rig = _MediaRig()
        title = "gaps-harvest-fail"

        def _boom():
            raise RuntimeError("boom for the harvest test")

        shared_registry().submit(
            _boom, tool="play-download",
            labels={"owner": "play",
                    "chat": "telegram-bot:-1001234567",
                    "title": title, "requester": TG_UID})
        rig.wait_job(title, "failed")
        rig.h._harvest_play_downloads(
            "telegram-bot:-1001234567", rig.chat)
        self.assertTrue(rig.gw.sends, "harvest sent nothing")
        sent = rig.gw.sends[0]
        self.assertIn(f"tg://user?id={TG_UID}", sent.text, sent.text)
        self.assertEqual(sent.kwargs.get("parse_mode"), "HTML")

    def test_harvest_restart_loss_tags_requester(self):
        rig = _MediaRig()
        db = rig.h.context.db
        rig.h._play_dl_db()  # the CREATE TABLE submit
        db.drain(timeout=5.0)  # ... lands before the row insert
        db.execute(
            "INSERT OR REPLACE INTO play_download_jobs "
            "(job_id, chat_key, title, boot_id, status, created_at) "
            "VALUES (?,?,?,?,?,?)",
            ("gaps-lost-1", "telegram-bot:-1001234567",
             "gaps-lost-title", "some-old-boot", "running",
             time.time()))
        # The row's requester rides the ledger, not the job.
        db.execute(
            "UPDATE play_download_jobs SET requester = ? "
            "WHERE job_id = ?", (TG_UID, "gaps-lost-1"))
        rig.h._harvest_play_downloads(
            "telegram-bot:-1001234567", rig.chat)
        self.assertTrue(rig.gw.sends, "harvest sent nothing")
        sent = rig.gw.sends[0]
        self.assertIn("gaps-lost-title", sent.text, sent.text)
        self.assertIn(f"tg://user?id={TG_UID}", sent.text, sent.text)

    def test_harvest_in_dm_tags_nobody(self):
        from nomorals.core.jobs import shared_registry

        rig = _MediaRig()
        rig.chat = ChatRef(platform="telegram-bot", chat_id="42",
                           kind=ChatKind.DM)
        title = "gaps-harvest-dm"

        def _boom():
            raise RuntimeError("boom for the dm test")

        shared_registry().submit(
            _boom, tool="play-download",
            labels={"owner": "play",
                    "chat": "telegram-bot:42",
                    "title": title, "requester": TG_UID})
        rig.wait_job(title, "failed")
        rig.h._harvest_play_downloads("telegram-bot:42", rig.chat)
        self.assertTrue(rig.gw.sends, "harvest sent nothing")
        sent = rig.gw.sends[0]
        self.assertNotIn(f"tg://user?id={TG_UID}", sent.text,
                         sent.text)


# ── G4: voice-note transcript ────────────────────────────────────

class _VoiceRig:
    """A bare RuntimeVoiceMixin (test_clonevoice.py's shape)."""

    def __init__(self, *, kind=ChatKind.GROUP, chat_id="-1001234567"):
        from nomorals.agents.partner import runtime_voice as rv
        from nomorals.social.chat.base import ChatRef as _CR

        class H(rv.RuntimeVoiceMixin):
            @staticmethod
            def _ref_from_key(key):
                plat, _, cid = key.partition(":")
                return _CR(platform=plat or "local",
                           chat_id=cid or key)

        self.h = H()
        self.gw = _FakeGateway(_FakeAdapter(), "telegram-bot")
        self.h.context = SimpleNamespace(
            extras={"gateway": self.gw})
        self.h.gateway = self.gw
        self.chat = ChatRef(platform="telegram-bot", chat_id=chat_id,
                            kind=kind)
        self.msg = SimpleNamespace(
            chat=self.chat, text="/voice say hello", meta={},
            sender=TG_NAME, sender_id=TG_UID,
            sender_username=TG_USERNAME, message_id="55",
            reply_to="")

    def deliver(self, text):
        from nomorals.social.chat.voice_transport import (
            VoiceDelivery,
        )

        path = os.path.join(tempfile.gettempdir(),
                            "gaps-voice-note.wav")
        with open(path, "wb") as fh:
            fh.write(b"RIFF....WAVE")
        with mock.patch(
                "nomorals.social.chat.voice_transport"
                ".send_voice_note",
                return_value=VoiceDelivery(
                    ok=True, voice_note=True)) as _patched:
            return self.h._deliver_voice_note(
                "telegram-bot:-1001234567", path, text,
                "piper", message=self.msg)


class VoiceTranscriptTagTests(unittest.TestCase):
    def test_long_transcript_tags_requester_in_group(self):
        rig = _VoiceRig()
        text = "word " * 400  # > 1024 chars: rides beside the note
        rig.deliver(text)
        self.assertTrue(rig.gw.sends, "transcript never sent")
        sent = rig.gw.sends[0]
        self.assertTrue(sent.text.startswith("@peacethefirst "),
                        sent.text)
        self.assertEqual(sent.kwargs.get("parse_mode"), "")

    def test_long_transcript_untagged_in_dm(self):
        rig = _VoiceRig(kind=ChatKind.DM, chat_id="42")
        text = "word " * 400
        rig.deliver(text)
        self.assertTrue(rig.gw.sends, "transcript never sent")
        sent = rig.gw.sends[0]
        self.assertNotIn("@peacethefirst", sent.text, sent.text)


if __name__ == "__main__":
    unittest.main()
