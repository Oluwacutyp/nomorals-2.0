from nomorals.social.chat.calldesk import (
    CallDesk, CallState, FramePump, parse_command, render_status, route_plan,
)


def test_inbound_ring_answer_active_hangup():
    d = CallDesk()
    c, act = d.incoming("c1", "peer@s.whatsapp.net")
    assert act == "ring" and c.state is CallState.RINGING
    assert c.apply("accept") and c.apply("media_up")
    assert c.state is CallState.ACTIVE
    assert c.apply("hangup") and c.state is CallState.ENDED
    assert not c.apply("hangup")  # exactly-once terminal


def test_duplicate_offer_deduped_and_illegal_refused():
    d = CallDesk()
    d.incoming("c1", "p")
    _, act = d.incoming("c1", "p")
    assert act == "duplicate"
    assert not d.calls["c1"].apply("media_up")  # not answered yet


def test_anticall_rejects_but_allowlist_rings():
    d = CallDesk(anticall=True, allow=frozenset({"owner"}))
    c, act = d.incoming("a", "stranger")
    assert act == "reject" and c.end_reason == "anticall"
    _, act = d.incoming("b", "owner")
    assert act == "ring"


def test_auto_answer_only_allowlisted():
    d = CallDesk(auto_answer=True, allow=frozenset({"owner"}))
    _, act = d.incoming("a", "stranger")
    assert act == "ring"
    d2 = CallDesk(auto_answer=True, allow=frozenset({"owner"}))
    c, act = d2.incoming("b", "owner", video=True)
    assert act == "answer" and c.video and c.state is CallState.CONNECTING


def test_outbound_offer_ring_reject_and_busy():
    d = CallDesk()
    c, act = d.place("o1", "peer", video=True)
    assert act == "offer" and c.state is CallState.OFFERING
    _, act = d.place("o2", "peer2")
    assert act == "busy"
    assert c.apply("ringing") and c.apply("reject")


def test_frame_pump_60ms_bounded_drop_oldest():
    p = FramePump(capacity_frames=2)
    frame = b"\x00\x00" * 960
    assert p.push(frame * 3) == 3 and p.dropped == 1
    assert p.pull() == frame and p.pull() == frame and p.pull() is None
    assert p.push(b"\x00" * 100) == 0  # partial frame never emitted


def test_routes_and_command_surface():
    assert route_plan()[0] == "baileys-voip"
    assert "cloud-calling" not in route_plan(video=True)
    assert route_plan(business=True)[0] == "cloud-calling"
    assert parse_command("") == ("status", [])
    assert parse_command("place x video") == ("place", ["x", "video"])
    assert "call desk" in render_status(CallDesk())


def test_fake_source_plan_avatar_loop_and_refusals():
    from nomorals.social.chat.calldesk import fake_source_plan
    plan = fake_source_plan("avatar")
    assert plan["ok"] and any("lip-sync" in s for s in plan["steps"])
    assert fake_source_plan("loop", "~/c.mp4")["ok"]
    assert not fake_source_plan("loop")["ok"]          # clip required
    assert not fake_source_plan("hologram")["ok"]      # unknown refused


def test_bridge_voip_stub_honest_until_installed():
    from nomorals.social.chat.calldesk import bridge_voip_status, render_fakecall
    off = bridge_voip_status(env={})
    assert not off["available"] and "not installed" in off["note"]
    assert "cannot dial" in off["note"]
    on = bridge_voip_status(env={"NM_BRIDGE_VOIP": "baileys-voip"})
    assert on["available"] and on["leg"] == "baileys-voip"
    assert "⏳" in render_fakecall("avatar", env={})
    assert "✅" in render_fakecall("avatar", env={"NM_BRIDGE_VOIP": "meowcaller"})


def test_parse_fakecall():
    from nomorals.social.chat.calldesk import parse_fakecall
    assert parse_fakecall("") == ("avatar", "")
    assert parse_fakecall("loop ~/c.mp4") == ("loop", "~/c.mp4")
    assert parse_fakecall("screen") == ("screen", "")


def test_calldesk_fakecall_owner_only_registered_once():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS, CONTROL_COMMANDS, LIST_GROUPS, LIST_ONELINERS,
        PUBLIC_COMMANDS)
    for kind in ("calldesk", "fakecall"):
        assert kind in CONTROL_COMMANDS and kind not in PUBLIC_COMMANDS
        assert kind in COMMAND_DETAILS and kind in LIST_ONELINERS
        assert sum(k.count(kind) for _t, k in LIST_GROUPS) == 1


def test_fakecall_store_persist_exactly_once_and_arm(tmp_path):
    from nomorals.social.chat.calldesk import FakeCallStore
    path = tmp_path / "fakecall.json"
    store = FakeCallStore(path)
    assert not store.armed and not store.set_enabled(True)  # no clip yet
    assert store.set_clip("/clips/me.mp4", key="wa:self:1") == "set"
    assert store.armed and store.clip_name == "me.mp4"
    # Redelivered command: exactly once, nothing changes.
    assert store.set_clip("/clips/other.mp4", key="wa:self:1") == "duplicate"
    assert store.clip == "/clips/me.mp4"
    assert store.set_enabled(False) and not store.armed
    # Persisted across instances (restart).
    again = FakeCallStore(path)
    assert again.clip == "/clips/me.mp4" and not again.enabled
    assert again.set_clip("/clips/x.mp4", key="wa:self:1") == "duplicate"
    assert again.set_enabled(True) and again.armed
    # Auto-answer claim exactly once, persisted.
    assert again.claim_answer("call-1")
    assert not again.claim_answer("call-1")
    assert not FakeCallStore(path).claim_answer("call-1")


def test_fakecall_self_chat_proof_and_replied_video():
    from nomorals.social.chat.calldesk import is_self_chat, replied_video
    assert is_self_chat("whatsapp", "dm", "234@s.whatsapp.net",
                        "234@s.whatsapp.net", {"self_chat": True})
    assert is_self_chat("whatsapp", "dm", "234@s.whatsapp.net",
                        "234:12@s.whatsapp.net", {"from_owner": True})
    # Group / other DM / unproven sender never qualify.
    assert not is_self_chat("whatsapp", "group", "1@g.us", "234",
                            {"self_chat": True})
    assert not is_self_chat("whatsapp", "dm", "999@s.whatsapp.net",
                            "234@s.whatsapp.net", {"from_owner": True})
    assert not is_self_chat("whatsapp", "dm", "234@s.whatsapp.net",
                            "234@s.whatsapp.net", {})
    meta = {"replied_media_local": {"path": "/tmp/v.mp4",
                                    "kind": "video", "mime": "video/mp4",
                                    "name": "v.mp4"}}
    assert replied_video(meta) == ("/tmp/v.mp4", "v.mp4")
    assert replied_video({"replied_media_local": {
        "path": "/tmp/p.jpg", "kind": "image"}}) == ("", "")
    assert replied_video({}, [{"path": "/tmp/a.mp4", "kind": "video"}]) \
        == ("/tmp/a.mp4", "")


def test_fakecall_desk_auto_answers_video_over_anticall(tmp_path):
    from nomorals.social.chat.calldesk import CallDesk, FakeCallStore
    store = FakeCallStore(tmp_path / "f.json")
    store.set_clip("/clips/me.mp4", key="k1")
    desk = CallDesk(anticall=True, fakecall=store)
    call, act = desk.incoming("v1", "stranger", video=True)
    assert act == "answer_fake" and call.video_source == "/clips/me.mp4"
    assert call.state is CallState.CONNECTING
    _, act = desk.incoming("v1", "stranger", video=True)
    assert act == "duplicate"  # exactly once
    # Voice offer: not fake-answered, anticall still rejects.
    _, act = desk.incoming("a1", "stranger", video=False)
    assert act == "reject"
    # Disarmed: video offer back to anticall reject.
    store.set_enabled(False)
    desk2 = CallDesk(anticall=True, fakecall=store)
    _, act = desk2.incoming("v2", "stranger", video=True)
    assert act == "reject"


def test_fakecall_parse_command_and_status(tmp_path):
    from nomorals.social.chat.calldesk import (
        FakeCallStore, parse_fakecall_command, render_fakecall_status)
    assert parse_fakecall_command("") == ("status", "")
    assert parse_fakecall_command("on") == ("on", "")
    assert parse_fakecall_command("off") == ("off", "")
    assert parse_fakecall_command("loop ~/c.mp4") == ("source", "loop ~/c.mp4")
    store = FakeCallStore(tmp_path / "f.json")
    assert "self-chat" in render_fakecall_status(store, env={})
    store.set_clip("/clips/me.mp4", key="k")
    out = render_fakecall_status(store, env={})
    assert "ON" in out and "me.mp4" in out and "⏳" in out


def test_fakecall_handler_reply_to_video_self_chat_only(tmp_path,
                                                         monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)
    from nomorals.social.chat.base import ChatMessage, ChatRef

    class Host(RuntimeExpressionMixin):
        pass

    host = Host()
    meta = {"self_chat": True, "from_owner": True,
            "replied_media_local": {"path": "/clips/me.mp4",
                                    "kind": "video", "mime": "video/mp4",
                                    "name": "me.mp4"}}
    msg = ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id="234@s.whatsapp.net",
                     kind="dm", peer="234@s.whatsapp.net"),
        incoming=True, text="/fakecall", sender_id="234@s.whatsapp.net",
        message_id="m1", reply_to="v1", meta=dict(meta))
    out = host._control_fakecall("", msg)
    assert "clip set and ON" in out and "me.mp4" in out
    # Same command redelivered: exactly once.
    out = host._control_fakecall("", msg)
    assert "already set" in out
    # Group quote never harvested.
    group = ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id="1@g.us", kind="group"),
        incoming=True, text="/fakecall", sender_id="234@s.whatsapp.net",
        message_id="m2", reply_to="v2", meta=dict(meta))
    assert "not set" in host._control_fakecall("", group)
    # on/off/status doors.
    assert "off" in host._control_fakecall("off", msg)
    assert "ON" in host._control_fakecall("on", msg)
    assert "me.mp4" in host._control_fakecall("status", msg)


def test_fakecall_speed_slow_play_plan_and_store(tmp_path):
    from nomorals.social.chat.calldesk import (
        FakeCallStore, fakecall_playback_plan, parse_fakecall_command)
    assert parse_fakecall_command("speed 0.5") == ("speed", "0.5")
    plan = fakecall_playback_plan("/c.mp4", speed=0.5, clip_duration_s=20)
    assert plan["effective_duration_s"] == 40.0  # half speed, twice as long
    assert plan["ffmpeg_video"] == "setpts=PTS/0.5"
    assert plan["ffmpeg_audio"] == "atempo=0.5"
    assert fakecall_playback_plan(speed=0.25)["ffmpeg_audio"] == \
        "atempo=0.5,atempo=0.5"
    store = FakeCallStore(tmp_path / "f.json")
    assert store.set_speed(0.5) and not store.set_speed(0.1)
    assert not store.set_speed(3)
    assert FakeCallStore(tmp_path / "f.json").speed == 0.5  # persisted


def test_fakecall_once_plays_to_exact_end_then_hangup(tmp_path):
    from nomorals.social.chat.calldesk import (
        FakeCallStore, fakecall_playback_plan, parse_duration)
    plan = fakecall_playback_plan(speed=0.5, mode="once",
                                  clip_duration_s=20)
    assert plan["hangup_after_s"] == 40.0 and plan["end_action"] == "hangup"
    # Duration cap beats clip end; parse shapes.
    assert parse_duration("45s") == 45 and parse_duration("1:30") == 90
    assert parse_duration("2m") == 120 and parse_duration("off") == 0
    assert parse_duration("soon") is None
    capped = fakecall_playback_plan(mode="once", duration_s=15,
                                    clip_duration_s=60)
    assert capped["hangup_after_s"] == 15
    loop_capped = fakecall_playback_plan(mode="loop", duration_s=30)
    assert loop_capped["hangup_after_s"] == 30
    store = FakeCallStore(tmp_path / "f.json")
    assert store.set_mode("once") and store.set_duration(45)
    assert not store.set_mode("hologram") and not store.set_duration(-1)
    again = FakeCallStore(tmp_path / "f.json")
    assert again.mode == "once" and again.duration_s == 45


def test_fakecall_talkthrough_devon_talks_through_video(tmp_path):
    from nomorals.social.chat.calldesk import FakeCallStore
    store = FakeCallStore(tmp_path / "f.json")
    store.set_clip("/clips/me.mp4", key="k")
    assert store.set_talkthrough(True)
    plan = store.playback_plan(clip_duration_s=20)
    assert plan["talkthrough"] and plan["mode"] == "talkthrough"
    assert plan["ffmpeg_audio"] is None  # her voice replaces clip audio
    assert "Devon voice" in plan["audio"]
    assert any("lip-sync" in s for s in plan["steps"])
    assert any("talks through" in s for s in plan["steps"])
    assert FakeCallStore(tmp_path / "f.json").talkthrough
    store.set_talkthrough(False)
    assert store.mode == "loop" and not store.talkthrough


def test_fakecall_desk_timed_end_hangup_exactly_once(tmp_path):
    import time as _time
    from nomorals.social.chat.calldesk import CallDesk, FakeCallStore
    store = FakeCallStore(tmp_path / "f.json")
    store.set_clip("/clips/me.mp4", key="k")
    store.set_mode("once")
    store.set_duration(30)
    store.set_speed(0.5)
    desk = CallDesk(anticall=True, fakecall=store)
    call, act = desk.incoming("v1", "stranger", video=True)
    assert act == "answer_fake"
    assert call.playback["mode"] == "once"
    assert call.playback["speed"] == 0.5
    assert call.deadline > _time.time()
    assert desk.tick(now=call.deadline - 1) == []
    ended = desk.tick(now=call.deadline + 1)
    assert ended == [call] and call.state is CallState.ENDED
    assert call.end_reason == "fakecall_end"
    assert desk.tick(now=call.deadline + 2) == []  # exactly once


def test_fakecall_handler_modes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)
    from nomorals.social.chat.base import ChatMessage, ChatRef

    class Host(RuntimeExpressionMixin):
        pass

    host = Host()
    meta = {"self_chat": True, "from_owner": True,
            "replied_media_local": {"path": "/clips/me.mp4",
                                    "kind": "video", "mime": "video/mp4",
                                    "name": "me.mp4"}}
    msg = ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id="234@s.whatsapp.net",
                     kind="dm", peer="234@s.whatsapp.net"),
        incoming=True, text="/fakecall", sender_id="234@s.whatsapp.net",
        message_id="m1", reply_to="v1", meta=dict(meta))
    host._control_fakecall("", msg)
    assert "0.5x" in host._control_fakecall("speed 0.5", msg)
    assert "usage" in host._control_fakecall("speed 9", msg)
    assert "mode once" in host._control_fakecall("mode once", msg)
    assert "ends call at 45s" in host._control_fakecall(
        "duration 45s", msg)
    out = host._control_fakecall("talkthrough", msg)
    assert "talkthrough" in out and "talks through" in out
    assert "mode loop" in host._control_fakecall("mode loop", msg)


def _adapter(tmp_path):
    from nomorals.social.chat.whatsapp import WhatsAppAdapter
    adapter = WhatsAppAdapter(
        media_dir=str(tmp_path / "media"),
        outbox_dir=str(tmp_path / "outbox"), outbox_enabled=False)
    sent = []

    def fake_admin(cmd, payload, *, timeout=30.0):
        sent.append((cmd, dict(payload)))
        return {"ok": True, "call_id": "c9", "frames": 100,
                "dropped": 0}

    adapter._admin_cmd = fake_admin
    return adapter, sent


def test_adapter_call_envelopes_place_hangup_status(tmp_path):
    adapter, sent = _adapter(tmp_path)
    assert adapter.place_call("123@s.whatsapp.net", video=True,
                              video_source="/clips/me.mp4",
                              dedupe_key="k1")["ok"]
    assert sent[-1] == ("call_place", {
        "to": "123@s.whatsapp.net", "video": True,
        "video_source": "/clips/me.mp4", "dedupe_key": "k1"})
    assert adapter.hangup_call("c9")["ok"]
    assert sent[-1] == ("call_hangup", {"call_id": "c9"})
    assert adapter.call_status()["ok"]
    assert sent[-1][0] == "call_status"
    assert not adapter.place_call("")["ok"]
    assert not adapter.hangup_call("")["ok"]


def test_adapter_send_call_pcm_chunks_to_bridge_cap(tmp_path):
    import base64
    adapter, sent = _adapter(tmp_path)
    frame = b"\x01\x00" * 960
    res = adapter.send_call_pcm("c9", frame * 250)  # 15s -> 3 envelopes
    assert res["ok"] and res["sent_bytes"] == len(frame) * 250
    assert [c for c, _ in sent] == ["call_pcm"] * 3
    sizes = [len(base64.b64decode(p["pcm_b64"])) for _, p in sent]
    assert sizes == [192000, 192000, 96000]  # 6s cap, mirrors bridge
    assert not adapter.send_call_pcm("c9", b"\x00")["ok"]  # odd bytes
    assert not adapter.send_call_pcm("", frame)["ok"]


def test_adapter_consumes_call_broadcasts_and_pcm(tmp_path):
    import base64
    adapter, _sent = _adapter(tmp_path)
    seen = []
    adapter.on_call_pcm = lambda cid, frm, pcm: seen.append((cid, len(pcm)))
    frame = b"\x02\x00" * 960
    # Incoming/state/video-error update the row, never chat.
    assert adapter._consume_call_broadcast({
        "type": "call_incoming", "call_id": "c1",
        "from": "456@s.whatsapp.net", "video": True, "group": False})
    assert adapter._consume_call_broadcast({
        "type": "call_state", "call_id": "c1", "state": "active"})
    # PCM in: whole frames + a split frame across envelopes.
    for chunk in (frame, frame[:1000], frame[1000:]):
        assert adapter._consume_call_broadcast({
            "type": "call_pcm_in", "call_id": "c1",
            "from": "456@s.whatsapp.net", "sample_rate": 16000,
            "frame_ms": 60,
            "pcm_b64": base64.b64encode(chunk).decode()})
    assert seen == [("c1", 1920), ("c1", 1000), ("c1", 920)]
    assert adapter.pull_call_pcm("c1") == frame * 2  # tail rejoined
    assert adapter.pull_call_pcm("c1") == b""
    rows = adapter.call_rows()
    assert rows[0]["state"] == "active" and rows[0]["video"]
    assert rows[0]["pcm_frames"] == 2
    # Bad envelopes dropped, not guessed.
    assert not adapter._consume_call_broadcast({
        "type": "call_pcm_in", "call_id": "c1", "sample_rate": 8000,
        "pcm_b64": base64.b64encode(frame).decode()})
    assert not adapter._consume_call_broadcast({
        "type": "call_pcm_in", "call_id": "c1", "pcm_b64": "!!!"})
    assert not adapter._consume_call_broadcast({"type": "call_state"})
    assert adapter._consume_call_broadcast({
        "type": "call_video_error", "call_id": "c1",
        "error": "ffmpeg exited"})
    assert adapter.call_rows()[0]["video_error"] == "ffmpeg exited"


def test_deadline_scheduler_tick_caller_exactly_once():
    from nomorals.social.chat.calldesk import DeadlineScheduler
    timers = []

    class FakeTimer:
        def __init__(self, delay, fn):
            self.delay, self.fn = delay, fn
            self.daemon = False
            self.started = self.cancelled = False
            timers.append(self)

        def start(self):
            self.started = True

        def cancel(self):
            self.cancelled = True

    fired = []
    sched = DeadlineScheduler(timer_factory=FakeTimer)
    assert sched.schedule("c1", 40, fired.append)
    assert not sched.schedule("c1", 40, fired.append)  # duplicate refused
    assert sched.pending() == ["c1"] and timers[0].delay == 40
    assert timers[0].daemon and timers[0].started
    timers[0].fn()  # deadline lands
    assert fired == ["c1"] and sched.pending() == []
    assert sched.schedule("c1", 5, fired.append)  # fresh arm after fire
    assert sched.cancel("c1") and timers[1].cancelled
    assert not sched.cancel("c1")
    assert not sched.schedule("", 5, fired.append)
    assert not sched.schedule("c2", -1, fired.append)


def test_probe_clip_duration_and_wire_plan():
    import json as _json
    from nomorals.social.chat.calldesk import (
        playback_wire_plan, probe_clip_duration)

    class Out:
        stdout = _json.dumps({"format": {"duration": "20.5"}})

    seen = []
    assert probe_clip_duration(
        "/c.mp4", runner=lambda *a, **k: seen.append(a[0]) or Out()) == 20.5
    assert seen[0][0] == "ffprobe" and seen[0][-1] == "/c.mp4"
    def boom(*a, **k):
        raise FileNotFoundError("no ffprobe")
    assert probe_clip_duration("/c.mp4", runner=boom) is None
    assert probe_clip_duration("") is None
    wire = playback_wire_plan({"speed": 9, "mode": "once",
                               "hangup_after_s": 40, "duration_s": 0})
    assert wire == {"speed": 2.0, "mode": "once", "talkthrough": False,
                    "hangup_after_s": 40.0}
    assert playback_wire_plan({"mode": "hologram"})["mode"] == "loop"
    assert playback_wire_plan({"mode": "talkthrough"})["talkthrough"]


def test_adapter_playback_envelope_and_video_ended(tmp_path):
    adapter, sent = _adapter(tmp_path)
    plan = {"speed": 0.5, "mode": "once", "hangup_after_s": 40}
    assert adapter.answer_call("c1", "456@s.whatsapp.net", video=True,
                               video_source="/clips/me.mp4",
                               playback=plan)["ok"]
    assert sent[-1][0] == "call_answer"
    assert sent[-1][1]["playback"] == {
        "speed": 0.5, "mode": "once", "talkthrough": False,
        "hangup_after_s": 40.0}
    ended = []
    adapter.on_call_video_ended = ended.append
    assert adapter._consume_call_broadcast({
        "type": "call_video_ended", "call_id": "c1", "mode": "once",
        "speed": 0.5})
    assert ended and ended[0]["video_ended"]
    assert adapter.call_rows()[0]["playback_mode"] == "once"


def test_runtime_fakecall_deadline_arm_and_end_once(tmp_path):
    # The tick caller: arm timer + pump-ended callback, end once.
    from nomorals.agents.partner.runtime_provision import (
        RuntimeProvisionMixin)
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)

    class Host(RuntimeProvisionMixin, RuntimeExpressionMixin):
        pass

    host = Host()
    hung = []

    class Adapter:
        on_call_video_ended = None

        def hangup_call(self, call_id):
            hung.append(call_id)
            return {"ok": True}

    adapter = Adapter()
    desk = host._call_desk()
    from nomorals.social.chat.calldesk import Call
    call = Call("v9", "456@s.whatsapp.net", video=True)
    call.apply("offer_received")
    call.apply("accept", "fakecall")
    call.deadline = 1.0  # long past
    desk.calls["v9"] = call
    assert host._fakecall_arm_deadline(
        "v9", adapter, {"hangup_after_s": 3600})
    assert host._fakecall_scheduler().pending() == ["v9"]
    assert callable(adapter.on_call_video_ended)
    # Pump-ended trigger ends it; timer trigger after is a no-op.
    adapter.on_call_video_ended({"call_id": "v9"})
    assert hung == ["v9"] and call.state is CallState.ENDED
    assert call.end_reason == "fakecall_end"
    assert host._fakecall_scheduler().pending() == []
    assert not host._fakecall_end_call("v9", adapter)
    assert hung == ["v9"]  # exactly once


def test_adapter_send_call_directives_chunks_and_wire(tmp_path):
    from nomorals.media.director.talkthrough import Directive
    adapter, sent = _adapter(tmp_path)
    replies = []

    def fake_admin(cmd, payload, *, timeout=30.0):
        sent.append((cmd, dict(payload)))
        n = len(payload["directives"])
        replies.append(n)
        return {"ok": True, "accepted": n, "dropped": 0, "queued": n}

    adapter._admin_cmd = fake_admin
    dirs = [Directive(t=i / 15, viseme="open", mouth_open=0.8,
                      speaking=True) for i in range(100)]
    out = adapter.send_call_directives("c1", dirs)
    assert out == {"ok": True, "call_id": "c1", "accepted": 100,
                   "dropped": 0, "queued": 10}
    assert replies == [90, 10]  # bridge queue bound chunks
    assert sent[0][0] == "call_directive"
    wire = sent[0][1]["directives"][0]
    assert wire["viseme"] == "open" and wire["mouth_open"] == 0.8
    assert set(wire) <= {"t", "viseme", "mouth_open", "mouth_width",
                         "mouth_round", "jaw_drop", "brow_lift",
                         "head_dx", "head_dy", "blink", "speaking"}
    # plain dicts ride too, junk keys stripped
    assert adapter.send_call_directives(
        "c1", [{"mouth_open": 0.5, "evil": "x"}])["ok"]
    assert sent[-1][1]["directives"] == [{"mouth_open": 0.5}]
    assert not adapter.send_call_directives("", dirs)["ok"]
    assert not adapter.send_call_directives("c1", [])["ok"]
    assert not adapter.send_call_directives("c1", ["junk"])["ok"]
