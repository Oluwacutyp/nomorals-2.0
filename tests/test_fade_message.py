"""Per-message fade (parity gap 1) — fade <seconds> <text>.

Converged into chatops (send home + media extraction +
/unsend delete verbs), not a parallel surface.  Covered:
registry/owner-only, plain + dot grammar claiming only the
exact shape, scheduler exactly-once (duplicate arm, double
tick, first-read re-anchor, delete error never retries),
WA/TG/bot handler legs over fake adapters, reply-media
fade, no-echo confirmation, honest no-id / standing-stop /
bad-fuse refusals, journal send + faded.
"""
from __future__ import annotations

import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.base import (  # noqa: E402
    ChatKind, ChatMessage, ChatRef)
from nomorals.social.chat.chatops import (  # noqa: E402
    CHATOPS_COMMANDS, FadeScheduler, parse_fade_args,
    plain_fade_tail)

WA_DM = ChatRef(platform="whatsapp",
                chat_id="2348011111111@s.whatsapp.net",
                kind=ChatKind.DM, title="Ada",
                peer="2348011111111@s.whatsapp.net")
TG_DM = ChatRef(platform="telegram", chat_id="777",
                kind=ChatKind.DM, title="Bob", peer="777")
BOT_GROUP = ChatRef(platform="telegram-bot", chat_id="-1009",
                    kind=ChatKind.GROUP, title="Room")


class _FakeTimer:
    def __init__(self, delay, fn):
        self.delay, self.fn = delay, fn
        self.started = self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


def _sched():
    timers = []

    def factory(delay, fn):
        timer = _FakeTimer(delay, fn)
        timers.append(timer)
        return timer

    return FadeScheduler(timer_factory=factory), timers


def _msg(chat, **kw):
    return ChatMessage(chat=chat, incoming=True,
                       sender_id="111", message_id="c1", **kw)


def test_registry_and_owner_only():
    assert "fade" in CHATOPS_COMMANDS
    assert "fade" in control.CONTROL_COMMANDS
    assert "fade" in control.COMMAND_DETAILS
    assert "fade" in control.LIST_ONELINERS
    assert "fade" not in control.PUBLIC_COMMANDS
    assert control.caller_may_run("fade", is_owner=True)
    assert not control.caller_may_run("fade", is_owner=False)
    homes = [m for _n, m in control.LIST_GROUPS if "fade" in m]
    assert len(homes) == 1


def test_parse_and_plain_grammar():
    assert parse_fade_args("30 the Words") == {
        "ok": True, "seconds": 30, "text": "the Words"}
    assert parse_fade_args("30s hi")["seconds"] == 30
    assert not parse_fade_args("")["ok"]
    assert not parse_fade_args("0 hi")["ok"]
    assert not parse_fade_args("soon hi")["ok"]
    assert not parse_fade_args("99999999 hi")["ok"]  # ceiling
    assert plain_fade_tail("fade 30 Keep Case") == "30 Keep Case"
    assert plain_fade_tail(".fade 5 hi") == "5 hi"
    assert plain_fade_tail("fade into the background") is None
    assert plain_fade_tail("faded 30 hi") is None
    assert plain_fade_tail("/fade 30 hi") is None


def test_scheduler_exactly_once_and_read_reanchor():
    sched, timers = _sched()
    fired = []
    assert sched.arm("k", seconds=30, now=100.0,
                     fire=lambda: fired.append(1))
    assert not sched.arm("k", seconds=30, now=100.0,
                         fire=lambda: fired.append(2))
    assert sched.tick(129.0) == [] and fired == []
    # first read re-anchors: due 120+30, fallback 130 is dead
    assert sched.note_read("k", now=120.0)
    assert not sched.note_read("k", now=125.0)
    assert sched.tick(149.0) == []
    assert sched.tick(150.0) == ["k"]
    assert sched.tick(999.0) == []  # never twice
    assert fired == [1]
    assert not sched.note_read("k", now=1000.0)


def test_scheduler_delete_error_never_retries():
    sched, _t = _sched()
    errors = []

    def boom():
        raise RuntimeError("route refused")

    sched.arm("x", seconds=5, now=0.0, fire=boom,
              on_error=errors.append)
    assert sched.tick(5.0) == ["x"]
    assert sched.tick(6.0) == []
    assert len(errors) == 1
    assert sched.pending() == []


class _FakeAdapter:
    def __init__(self, mid="m42"):
        self.calls = []
        self.mid = mid

    def send(self, chat, text):
        self.calls.append(("send", chat.chat_id, text))
        return SimpleNamespace(ok=True, error="",
                               message_id=self.mid)

    def send_media(self, chat, media, caption=""):
        self.calls.append(
            ("send_media", chat.chat_id, media.kind, caption))
        return {"ok": True, "message_id": self.mid}

    def admin_delete(self, chat, mid):
        self.calls.append(("admin_delete", chat.chat_id, mid))
        return {"ok": True}

    def revoke_message(self, chat, mid):
        self.calls.append(("revoke", chat.chat_id, mid))
        return {"ok": True}

    def delete_message(self, chat, mid):
        self.calls.append(("delete_message", chat.chat_id, mid))
        return {"ok": True}


def _runtime(tmp_path, adapters):
    from nomorals.agents.partner.runtime_chatops import (
        RuntimeChatOpsMixin)
    from nomorals.social.pairing import (
        AccountRecord, PairingRegistry)
    from nomorals.social.personal import (
        PersonalSurfaces, PersonalVault)

    registry = PairingRegistry(tmp_path / "paired.json")
    for platform in ("whatsapp", "telegram"):
        registry.upsert(AccountRecord(
            id=f"{platform}:owner", platform=platform,
            identity="owner", status="linked", created_at=1.0))
    personal = PersonalSurfaces(
        registry, PersonalVault(tmp_path / "personal"))
    svc = {"registry": registry, "personal": personal}

    class _RT(RuntimeChatOpsMixin):
        pass

    rt = object.__new__(_RT)
    rt._adapter_for = lambda platform: adapters.get(platform)
    rt._pairing_personal = lambda: svc
    sched, timers = _sched()
    rt._fade_sched = sched
    return rt, registry, personal, sched, timers


def test_wa_text_fade_end_to_end(tmp_path):
    wa = _FakeAdapter()
    rt, _reg, personal, sched, _t = _runtime(
        tmp_path, {"whatsapp": wa})
    out = rt._control_chatops("fade", "30 secret words here",
                              _msg(WA_DM))
    assert "fades in 30s" in out
    assert "secret words" not in out  # no echo / group leak
    assert wa.calls == [("send", WA_DM.chat_id,
                         "secret words here")]
    key = f"whatsapp:{WA_DM.chat_id}:m42"
    assert sched.pending() == [key]
    assert sched.tick(time.time() + 31) == [key]
    assert wa.calls[-1] == ("admin_delete", WA_DM.chat_id, "m42")
    assert sched.tick(time.time() + 999) == []
    kinds = [r["kind"] for r in
             personal.vault.journal("whatsapp:owner")]
    assert "message_fade_sent" in kinds
    assert "message_faded" in kinds


def test_tg_reply_media_fade(tmp_path):
    tg = _FakeAdapter(mid="77")
    rt, _reg, _p, sched, _t = _runtime(
        tmp_path, {"telegram": tg})
    msg = _msg(TG_DM, reply_to="55", meta={
        "replied_media_local": {"path": "/tmp/x.mp4",
                                "kind": "video"}})
    out = rt._control_chatops("fade", "10 watch this", msg)
    assert "fades in 10s" in out and "watch this" not in out
    assert tg.calls == [("send_media", "777", "video",
                         "watch this")]
    assert sched.tick(time.time() + 11)
    assert tg.calls[-1] == ("revoke", "777", "77")


def test_bot_group_fade(tmp_path):
    bot = _FakeAdapter(mid="9")
    rt, _reg, _p, sched, _t = _runtime(
        tmp_path, {"telegram-bot": bot})
    out = rt._control_chatops("fade", "5 hi room",
                              _msg(BOT_GROUP))
    assert "fades in 5s" in out and "hi room" not in out
    assert sched.tick(time.time() + 6)
    assert bot.calls[-1] == ("delete_message", "-1009", "9")


def test_honest_refusals_send_nothing(tmp_path):
    wa = _FakeAdapter(mid="")
    rt, registry, _p, sched, _t = _runtime(
        tmp_path, {"whatsapp": wa})
    out = rt._control_chatops("fade", "soon hi", _msg(WA_DM))
    assert "isn't a fade fuse" in out and wa.calls == []
    out = rt._control_chatops("fade", "30", _msg(WA_DM))
    assert out.startswith("usage:") and wa.calls == []
    # no message id back: sent, but honestly NOT fading
    out = rt._control_chatops("fade", "30 hi", _msg(WA_DM))
    assert "will NOT fade" in out and sched.pending() == []
    # standing stop halts before any send
    registry.set_owner_stopped("whatsapp", True)
    wa.calls.clear()
    out = rt._control_chatops("fade", "30 hi", _msg(WA_DM))
    assert "standing stop" in out and wa.calls == []
