"""Channel heartbeat: claimed channels post on their own clock.

Pins: zero-traffic posting, tick+turn no-double-post, unclaimed
holds, WhatsApp newsletter rides channel_send (poll fails fast
+ dead-letters past the head), registrar idempotent without
churn (every 1m == every 60s, disabled preserved), cadence
off retires the job, dead-letter surfacing, configurable caps
(0 = unlimited), console posts+series buttons, designated WA
channel visibility, orchestration kind/claim/cancel, draft
one-shot shim on the agents scheduler.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from nomorals.agents.channel_heartbeat import (
    HEARTBEAT_JOB, channel_transport,
    ensure_channel_heartbeat_job, run_channel_heartbeat_once)
from nomorals.social.chat.group_surface import (
    GroupStore, GroupSurface)

# pinned to midday UTC: period boundaries must not flake
NOW = time.time() - (time.time() % 86400) + 12 * 3600
C = "telegram-bot:-100222"
UC = "telegram:-100333"
WA = "whatsapp:120363000000000000@newsletter"
G = "whatsapp:120363111111111111@g.us"


def _surface(tmp_path):
    return GroupSurface(GroupStore(tmp_path / "g.json").load())


def _claimed(surface, key=C, title="Gold Signals"):
    surface.note_channel_seen(key, title=title)
    surface.note_bot_admin(key, True)
    assert surface.claim_state(key)["claimed"]
    return key


class _Gateway:
    def __init__(self, adapters=None):
        self.adapters = adapters or {}
        self.sent = []

    def send(self, platform, chat, text, **kw):
        self.sent.append((platform, str(
            getattr(chat, "key", chat)), text,
            str(getattr(chat, "kind", ""))))
        return SimpleNamespace(ok=True, message_id="m1",
                               error="")


class _Ledger:
    def __init__(self):
        self.claims = {}

    def claim(self, key, surface, **kw):
        if key in self.claims and self.claims[key] != surface:
            return False
        self.claims[key] = surface
        return True

    def claimed_by(self, key, **kw):
        return self.claims.get(key, "")


def test_heartbeat_posts_with_zero_traffic(tmp_path):
    surface = _surface(tmp_path)
    _claimed(surface)
    surface.channel_enqueue(C, {"kind": "once", "text": "hello",
                                "due": NOW - 5, "source": "dm"})
    gateway = _Gateway({"telegram-bot": SimpleNamespace()})
    summary = run_channel_heartbeat_once(
        surface=surface, now=NOW, gateway=gateway,
        adapters=[("telegram-bot", SimpleNamespace())],
        claim=_Ledger(), notify=None, bot_wait_s=0)
    assert summary["posted"] == 1
    assert len(gateway.sent) == 1
    assert "hello" in gateway.sent[0][2]
    assert surface.channel_queue(C) == []


def test_tick_and_turn_do_not_double_post(tmp_path):
    surface = _surface(tmp_path)
    _claimed(surface)
    surface.channel_enqueue(C, {"kind": "once", "text": "once",
                                "due": NOW - 5, "source": "dm"})
    gateway = _Gateway({"telegram-bot": SimpleNamespace()})
    adapters = [("telegram-bot", SimpleNamespace())]
    first = run_channel_heartbeat_once(
        surface=surface, now=NOW, gateway=gateway,
        adapters=adapters, claim=_Ledger(), notify=None,
        bot_wait_s=0)
    # the traffic drive at the same instant (force, like a
    # console post-now): entry already advanced — no repost
    send = channel_transport(gateway, SimpleNamespace(), C,
                             surface, now=NOW)
    assert surface.channel_cycle(C, now=NOW, send=send,
                                 force=True) == []
    second = run_channel_heartbeat_once(
        surface=surface, now=NOW + 120, gateway=gateway,
        adapters=adapters, claim=_Ledger(), notify=None,
        bot_wait_s=0)
    assert first["posted"] == 1 and second["posted"] == 0
    assert len(gateway.sent) == 1


def test_unclaimed_channel_holds(tmp_path):
    surface = _surface(tmp_path)
    surface.note_channel_seen(UC, title="Foreign")
    surface.channel_enqueue(UC, {"kind": "once", "text": "x",
                                 "due": NOW - 5,
                                 "source": "dm"})
    gateway = _Gateway({"telegram": SimpleNamespace()})
    summary = run_channel_heartbeat_once(
        surface=surface, now=NOW, gateway=gateway,
        adapters=[("telegram", SimpleNamespace())],
        claim=_Ledger(), notify=None, bot_wait_s=0)
    assert summary["posted"] == 0 and summary["held"] == 1
    assert gateway.sent == []
    assert len(surface.channel_queue(UC)) == 1


class _WAAdapter:
    def __init__(self):
        self.channel_sends = []

    def channel_send(self, chat, text="", *, media_path="",
                     caption=""):
        self.channel_sends.append((str(chat.chat_id), text,
                                   media_path, caption))
        return {"ok": True, "message_id": "wa1"}


def test_whatsapp_newsletter_uses_channel_send_verb(tmp_path):
    surface = _surface(tmp_path)
    surface.note_channel_seen(WA, title="WA Channel")
    surface.set_designated(WA, True, by="99")
    surface.channel_enqueue(WA, {"kind": "once", "text": "post",
                                 "due": NOW - 5,
                                 "source": "dm"})
    adapter = _WAAdapter()
    gateway = _Gateway({"whatsapp": adapter})
    summary = run_channel_heartbeat_once(
        surface=surface, now=NOW, gateway=gateway,
        adapters=[("whatsapp", adapter)], claim=_Ledger(),
        notify=None, bot_wait_s=0)
    assert summary["posted"] == 1
    assert len(adapter.channel_sends) == 1
    assert gateway.sent == []  # generic send never used


def test_whatsapp_poll_dead_letters_past_head(tmp_path):
    surface = _surface(tmp_path)
    surface.note_channel_seen(WA, title="WA Channel")
    surface.set_designated(WA, True, by="99")
    cfg = dict(surface.channel_cfg(WA))
    cfg["dead_letter_after"] = 2
    surface.update_settings(WA, channel=cfg)
    surface.channel_enqueue(WA, {
        "kind": "once", "text": "Q?",
        "poll": {"question": "Q?", "options": ["a", "b"]},
        "due": NOW - 10, "source": "dm"})
    surface.channel_enqueue(WA, {"kind": "once",
                                 "text": "after",
                                 "due": NOW - 5,
                                 "source": "dm"})
    adapter = _WAAdapter()
    gateway = _Gateway({"whatsapp": adapter})
    notes = []

    def notify(kind, title="", body=""):
        notes.append((kind, title, body))
        return {"ok": True}

    for step in range(3):
        run_channel_heartbeat_once(
            surface=surface, now=NOW + step * 120,
            gateway=gateway, adapters=[("whatsapp", adapter)],
            claim=_Ledger(), notify=notify, bot_wait_s=0)
    letters = surface.channel_dead_letters(WA)
    assert len(letters) == 1
    assert "polls" in letters[0]["error"]
    assert letters[0]["surfaced"] is True
    assert notes and notes[0][0] == "channel_dead_letter"
    assert "`/console`" in notes[0][2]
    # the queue moved past the dead head and posted "after"
    assert any("after" in s[1] for s in adapter.channel_sends)
    assert surface.channel_queue(WA) == []


def test_dead_letter_retry_forever_blocks(tmp_path):
    surface = _surface(tmp_path)
    _claimed(surface)
    cfg = dict(surface.channel_cfg(C))
    cfg["dead_letter_mode"] = "retry_forever"
    cfg["dead_letter_after"] = 1
    surface.update_settings(C, channel=cfg)
    surface.channel_enqueue(C, {"kind": "once", "text": "x",
                                "due": NOW - 5, "source": "dm"})

    def fail(text, entry):
        return False, "boom"

    for step in range(3):
        surface.channel_cycle(C, now=NOW + step * 60, send=fail,
                              force=True)
    assert len(surface.channel_queue(C)) == 1
    assert surface.channel_dead_letters(C) == []


class _FakeScheduler:
    def __init__(self):
        self.jobs = []
        self.removed = []
        self.added = 0
        self._seq = 0

    def list_jobs(self):
        return [dict(j) for j in self.jobs]

    def add(self, name, spec, payload_kind, payload, **kw):
        self._seq += 1
        self.added += 1
        # main-era formatting: every 1m is stored/listed 60s
        listed = "every 60s" if spec in ("every 1m",
                                         "every 60s") else spec
        job = {"id": f"j{self._seq}", "name": name,
               "spec": listed, "kind": "every",
               "enabled": True, "payload": payload}
        self.jobs.append(job)
        return dict(job)

    def remove(self, job_id):
        self.removed.append(job_id)
        self.jobs = [j for j in self.jobs
                     if j["id"] != job_id]
        return True

    def set_interval(self, job_id, seconds):
        for job in self.jobs:
            if job["id"] == job_id:
                job["spec"] = f"every {int(seconds)}s"
        return {"id": job_id}

    def set_enabled(self, job_id, enabled):
        for job in self.jobs:
            if job["id"] == job_id:
                job["enabled"] = enabled
        return {"id": job_id}


def test_registrar_idempotent_no_churn():
    sched = _FakeScheduler()
    first = ensure_channel_heartbeat_job(sched)
    assert first["status"] == "created"
    job_id = sched.jobs[0]["id"]
    sched.jobs[0]["enabled"] = False  # owner turned it off
    second = ensure_channel_heartbeat_job(sched)
    assert second["status"] == "unchanged"
    assert sched.added == 1 and sched.removed == []
    assert sched.jobs[0]["id"] == job_id
    assert sched.jobs[0]["enabled"] is False  # preserved


def test_registrar_cadence_change_and_off():
    sched = _FakeScheduler()
    ensure_channel_heartbeat_job(sched)
    sched.jobs[0]["enabled"] = False
    out = ensure_channel_heartbeat_job(sched, spec="every 5m")
    assert out["status"] == "updated"
    assert sched.jobs[0]["spec"] == "every 300s"
    assert sched.jobs[0]["enabled"] is False
    assert sched.removed == []  # retimed in place
    out = ensure_channel_heartbeat_job(sched, spec="off")
    assert out["status"] == "disabled" and out["removed"] == 1
    assert sched.jobs == []
    assert ensure_channel_heartbeat_job(None) is None


def test_caps_configurable_unlimited_default(tmp_path):
    surface = _surface(tmp_path)
    _claimed(surface)
    for i in range(105):  # past the old hard 100 cap
        assert surface.channel_enqueue(
            C, {"kind": "once", "text": f"p{i}",
                "due": NOW + 9999, "source": "dm"}) is not None
    cfg = dict(surface.channel_cfg(C))
    cfg["queue_cap"] = 105
    surface.update_settings(C, channel=cfg)
    assert surface.channel_enqueue(
        C, {"kind": "once", "text": "over", "due": NOW,
            "source": "dm"}) is None


def test_console_menu_has_posts_and_series(tmp_path):
    from nomorals.agents.partner.runtime_group import \
        RuntimeGroupMixin
    from nomorals.social.chat.group_surface import \
        default_surface

    class _Runtime(RuntimeGroupMixin):
        def __init__(self):
            self.gateway = _Gateway(
                {"telegram-bot": SimpleNamespace(
                    _bot_id=1,
                    admin_member=lambda c, u: {
                        "ok": True,
                        "result": {"status": "administrator"}})})
            self.context = SimpleNamespace(
                settings=SimpleNamespace(
                    workspace_dir=str(tmp_path)))
            self._group_surface_obj = default_surface(
                str(tmp_path))

        def _is_operator(self, message):
            return True

    rt = _Runtime()
    surface = rt._group_surface_obj
    surface.note_channel_seen(C, title="Gold Signals")
    msg = SimpleNamespace(
        chat=SimpleNamespace(key="telegram-bot:99",
                             platform="telegram-bot",
                             kind="dm", title=""),
        sender_id="99", sender="Boss", meta={},
        sender_username="boss", text="", message_id="1",
        reply_to="", ts=0.0)
    rt._control_console("", msg)
    out = rt._control_console("c1", msg)
    labels = [b[0] for row in (getattr(out, "buttons", None)
                               or []) for b in row]
    actions = [b[1] for row in (getattr(out, "buttons", None)
                                or []) for b in row]
    assert any("Posts" in label for label in labels)
    assert any("Series" in label for label in labels)
    assert "console c1 posts" in actions
    assert "console c1 series" in actions


def test_designated_wa_channel_visible_to_linked_admin(tmp_path):
    from nomorals.agents.partner.runtime_group import \
        RuntimeGroupMixin

    surface = _surface(tmp_path)
    surface.note_channel_seen(WA, title="WA Channel")
    surface.set_designated(WA, True, by="99")
    # group designates WA as its log channel
    block = dict(surface.store.settings(G).get("log_channel")
                 or {})
    block["channel"] = WA
    surface.update_settings(G, log_channel=block)

    class _Runtime(RuntimeGroupMixin):
        def __init__(self):
            self.gateway = _Gateway({"whatsapp": SimpleNamespace(
                admin_member=lambda c, u: {
                    "ok": True,
                    "result": {"status": "admin"
                               if str(c.key) == G
                               else "member"}})})

    rt = _Runtime()
    assert rt._console_channel_visible(surface, WA, "7") is True
    # undesignated: operator-only
    surface.set_designated(WA, False, by="99")
    assert rt._console_channel_visible(surface, WA, "7") is False


def test_orchestration_kind_cancel_sequence_refusal(tmp_path):
    from nomorals.community.orchestration import (
        Orchestrator, OrchestratorStore, SequenceStep,
        derive_target_kind)

    assert derive_target_kind(
        "whatsapp", "whatsapp:123@newsletter") == "channel"
    assert derive_target_kind(
        "telegram-bot", "telegram-bot:-100222") == "channel"
    assert derive_target_kind(
        "telegram-bot", "telegram-bot:-555") == "group"
    orch = Orchestrator(store=OrchestratorStore(tmp_path))
    post = orch.schedule_post("g1", "telegram-bot",
                              "telegram-bot:-100222", "hi",
                              NOW + 60)
    assert orch.cancel_post(post.id) is not None
    assert orch.posts == []
    with pytest.raises(ValueError):
        orch.start_sequence("g1", "", "themed-group-id",
                            [SequenceStep(text="x")])
    seq = orch.start_sequence(
        "g1", "telegram-bot", "telegram-bot:-100222",
        [SequenceStep(text="x")], now=NOW)
    assert orch.cancel_sequence(seq.id) is not None
    assert seq.done is True


def test_draft_schedule_shim_on_agents_scheduler(tmp_path):
    from nomorals.social.drafts import (
        DraftQueue, schedule_post)

    queue = DraftQueue(tmp_path / "drafts.db")
    draft = queue.create_draft("hello world", platforms=["x"])
    queue.propose(draft.id)
    sched = _FakeScheduler()
    job = schedule_post(sched, queue, draft.id, NOW + 3600,
                        platforms=["x"])
    assert job is not None
    assert queue.get(draft.id).status == "scheduled"
    assert sched.jobs[0]["payload"]["tool"] == "__draft_post__"
    assert sched.jobs[0]["payload"]["args"]["draft_id"] \
        == draft.id
    queue.close()
