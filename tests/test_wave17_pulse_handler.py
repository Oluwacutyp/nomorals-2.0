"""Wave-17 D: pulse free-text edit flow, per-group slots, and
handler side-send containment.

Pins: button -> prompt -> free text parsed/validated -> slot
updated (owner timezone, explicit zone, conversion), cancel /
timeout / invalid-retry, per-(scope, chat, actor) isolation;
group slots isolated from owner slots/timezone/policy with
admin/owner mutation rules; handler side sends routed per
audience at the gateway (public still runs in the room, owner
personal output goes private, foreign-room sends contained —
never a blanket refusal).
"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.agents import morning_pulse as mp
from nomorals.pulses import slots as slotlib
from nomorals.pulses.edit_flow import PulseEditFlow, parse_free_text
from nomorals.social.chat import control
from nomorals.social.chat.base import ChatKind, ChatRef, SendResult
from nomorals.social.chat.handler_containment import (
    AudienceFrame, frame_for_command, handler_audience,
    route_side_send)

GROUP_KEY = "telegram-bot:-100123"
GROUP_SCOPE = f"group:{GROUP_KEY}"


def _ctx(ws=None, extras=None):
    ws = ws or tempfile.mkdtemp()
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=ws, pulse=None),
        router=None, db=None, extras=extras or {})


def _no_scheduler():
    sched = MagicMock()
    sched.list_jobs.return_value = []
    sched.add.return_value = {"id": "job-1"}
    return patch("nomorals.agents.scheduler.Scheduler",
                 return_value=sched), sched


def _store(ctx):
    path = os.path.join(ctx.settings.workspace_dir,
                        "pulse_prefs.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


# ── free-text parsing (owner timezone) ───────────────────────────────

def test_parse_time_owner_tz_and_explicit_zone():
    cur = {"time": "06:00", "timezone": "Africa/Lagos"}
    verb, args, _ = parse_free_text(
        "time", "7:30pm", slot="morning", current=cur,
        reference_tz="Africa/Lagos")
    assert (verb, args) == ("set", ["morning", "time", "19:30"])
    verb, args, _ = parse_free_text(
        "time", "19:45 America/Denver", slot="morning",
        current=cur, reference_tz="Africa/Lagos")
    assert args == ["morning", "time", "19:45", "America/Denver"]
    verb, args, _ = parse_free_text(
        "time", "7am lagos", slot="morning", current=cur,
        reference_tz="America/Denver")
    assert args == ["morning", "time", "07:00", "Africa/Lagos"]


def test_parse_time_converts_reference_tz_to_slot_tz():
    # Owner reads 07:00 in Lagos; slot lives in Denver (UTC-7 in
    # Dec, Lagos UTC+1): 07:00 Lagos == 23:00 Denver previous day.
    cur = {"time": "06:00", "timezone": "America/Denver"}
    now = datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc)
    verb, args, summary = parse_free_text(
        "time", "07:00", slot="morning", current=cur,
        reference_tz="Africa/Lagos", now=now)
    assert args == ["morning", "time", "23:00"]
    assert "Africa/Lagos" in summary and "America/Denver" in summary


def test_parse_other_fields_and_plain_errors():
    cur = {"time": "06:00", "timezone": "Africa/Lagos"}
    assert parse_free_text("voice", "turn it on", slot="morning",
                           current=cur)[1] == ["morning", "on"]
    assert parse_free_text("enabled", "off", slot="morning",
                           current=cur)[0] == "off"
    assert parse_free_text("policy", "within 6h", slot="morning",
                           current=cur)[1] == ["morning", "window:6"]
    assert parse_free_text("title", "Gym Brief", slot="morning",
                           current=cur)[1] == ["morning", "Gym Brief"]
    assert parse_free_text("timezone", "denver", slot="morning",
                           current=cur)[1] == [
        "morning", "timezone", "America/Denver"]
    for field_name, bad in (("time", "banana"), ("time", "25:00"),
                            ("voice", "maybe"),
                            ("timezone", "Mars/Olympus")):
        try:
            parse_free_text(field_name, bad, slot="morning",
                            current=cur)
            raise AssertionError((field_name, bad))
        except slotlib.PulseConfigError as exc:
            assert str(exc)


# ── edit flow state machine ──────────────────────────────────────────

def _flow(clock=None):
    recorded = []
    flow = PulseEditFlow(
        ttl_s=300, clock=clock or time.time,
        record=lambda a, ok, detail="", status=None:
        recorded.append((a, ok, status)))
    return flow, recorded


def test_flow_button_prompt_answer_applies():
    flow, recorded = _flow()
    begun = flow.begin(
        scope="owner", chat_key="telegram-bot:111", actor_id="111",
        slot="morning", field_name="time",
        current={"time": "06:00", "timezone": "Africa/Lagos"},
        reference_tz="Africa/Lagos")
    assert "06:00" in begun["text"] and "cancel" in begun["text"]
    assert "Africa/Lagos" in begun["text"]
    out = flow.consume("7:30 pm", scope="owner",
                       chat_key="telegram-bot:111", actor_id="111")
    assert out["status"] == "ready"
    assert out["args"] == ["morning", "time", "19:30"]
    # Consumed exactly once.
    assert flow.consume("08:00", scope="owner",
                        chat_key="telegram-bot:111",
                        actor_id="111")["status"] == "none"
    assert recorded and recorded[-1][1] is True


def test_flow_cancel_timeout_invalid_retry_and_isolation():
    now = [1000.0]
    flow, recorded = _flow(clock=lambda: now[0])
    kw = dict(scope=GROUP_SCOPE, chat_key=GROUP_KEY,
              actor_id="admin1")
    flow.begin(slot="morning", field_name="time",
               current={"time": "06:00",
                        "timezone": "Africa/Lagos"},
               reference_tz="Africa/Lagos", **kw)
    # Another member / another chat / owner scope: never consumes.
    assert flow.consume("08:00", scope=GROUP_SCOPE,
                        chat_key=GROUP_KEY,
                        actor_id="member")["status"] == "none"
    assert flow.consume("08:00", scope="owner",
                        chat_key=GROUP_KEY,
                        actor_id="admin1")["status"] == "none"
    # Slash commands are not answers; flow stays armed.
    assert flow.consume("/ping", **kw)["status"] == "none"
    # Invalid: plain error, still armed, failure taught.
    bad = flow.consume("banana", **kw)
    assert bad["status"] == "invalid" and bad["attempts"] == 1
    assert any(a == "edit_flow:invalid" and ok is False
               for a, ok, _s in recorded)
    # Cancel drops it untouched.
    assert flow.consume("cancel", **kw)["status"] == "cancelled"
    # Timeout: late answer is told, never applied.
    flow.begin(slot="morning", field_name="time",
               current={"time": "06:00",
                        "timezone": "Africa/Lagos"},
               reference_tz="Africa/Lagos", **kw)
    now[0] += 301
    late = flow.consume("08:00", **kw)
    assert late["status"] == "expired"
    assert "expired" in late["text"]


def test_config_buttons_carry_edit_and_group_prefix():
    rows = [{"id": "morning", "time": "06:00",
             "timezone": "Africa/Lagos", "enabled": True,
             "voice": True}]
    payloads = [cb for row in slotlib.config_buttons(rows)
                for _label, cb in row]
    assert "pulse edit morning time" in payloads
    assert "pulse edit morning timezone" in payloads
    assert "pulse set morning time +15m" in payloads  # wave-14 kept
    group_payloads = [
        cb for row in slotlib.config_buttons(
            rows, command_prefix="pulse group")
        for _label, cb in row]
    assert "pulse group edit morning time" in group_payloads
    assert all(cb.startswith("pulse group")
               for cb in group_payloads)


# ── handle_pulse_command: edit flow end to end ───────────────────────

def test_command_edit_flow_updates_slot_durably():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        begun = mp.handle_pulse_command(
            ctx, "edit morning time", chat_key="telegram-bot:111",
            actor_id="111", is_owner=True)
        assert begun["ok"] and "Reply with" in begun["text"]
        assert begun["buttons"][0][0][1] == "pulse edit cancel"
        # A stranger's plain text in the same chat does not answer.
        other = mp.consume_pulse_edit_answer(
            ctx, "23:59", chat_key="telegram-bot:111",
            actor_id="999")
        assert other["status"] == "none"
        applied = mp.consume_pulse_edit_answer(
            ctx, "7:30pm", chat_key="telegram-bot:111",
            actor_id="111")
        assert applied["status"] == "applied" and applied["ok"]
        assert mp.slot_time(ctx, "morning") == "19:30"
        assert "19:30" in applied["text"]  # fresh config shown


def test_command_edit_cancel_and_bad_field():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        mp.handle_pulse_command(
            ctx, "edit morning timezone",
            chat_key="telegram-bot:111", actor_id="111",
            is_owner=True)
        cancelled = mp.handle_pulse_command(
            ctx, "edit cancel", chat_key="telegram-bot:111",
            actor_id="111", is_owner=True)
        assert cancelled["ok"] and "unchanged" in cancelled["text"]
        bad = mp.handle_pulse_command(
            ctx, "edit morning banana",
            chat_key="telegram-bot:111", actor_id="111",
            is_owner=True)
        assert not bad["ok"]


# ── per-group slots: isolation + admin rules ─────────────────────────

def test_group_edit_never_touches_owner_slots():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        owner = mp.edit_pulse(ctx, "set",
                              ["morning", "time", "06:30"])
        assert owner["ok"]
        group = mp.edit_pulse(
            ctx, "set", ["morning", "time", "09:00",
                         "America/Denver"], scope=GROUP_SCOPE)
        assert group["ok"] and group["scope"] == GROUP_SCOPE
        assert mp.slot_time(ctx, "morning") == "06:30"
        assert mp.slot_time(ctx, "morning",
                            scope=GROUP_SCOPE) == "09:00"
        # Group timezone edit rewrites the GROUP's, not owner's.
        tz = mp.edit_pulse(ctx, "set",
                           ["owner", "timezone", "Europe/London"],
                           scope=GROUP_SCOPE)
        assert "group timezone" in tz["message"]
        assert mp.owner_timezone(ctx) == "Africa/Lagos"
        assert mp.scope_timezone(ctx, GROUP_SCOPE) == \
            "Europe/London"
        store = _store(ctx)
        assert store["slots"]["morning"]["time"] == "06:30"
        assert store["groups"][GROUP_KEY]["slots"]["morning"][
            "time"] == "09:00"
        assert "owner_timezone" not in store.get("groups", {}).get(
            GROUP_KEY, {})
        # Removing a group slot leaves the owner's standing.
        mp.edit_pulse(ctx, "remove", ["evening"], scope=GROUP_SCOPE)
        assert "evening" not in mp.all_slots(ctx, scope=GROUP_SCOPE)
        assert "evening" in mp.all_slots(ctx)
        # Job names / markers are namespaced per group.
        spec = mp.all_slots(ctx, scope=GROUP_SCOPE)["morning"]
        assert spec["job_name"] != mp.PULSE_JOB_NAME
        assert "g" in spec["marker"]


def test_group_command_admin_gate_and_reads():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        # Member: reads fine, mutations denied plainly.
        status = mp.handle_pulse_command(
            ctx, "group status", chat_key=GROUP_KEY,
            actor_id="member")
        assert status["ok"] and GROUP_KEY in status["text"]
        denied = mp.handle_pulse_command(
            ctx, "group set morning time 09:00",
            chat_key=GROUP_KEY, actor_id="member")
        assert not denied["ok"] and "admins" in denied["text"]
        assert mp.slot_time(ctx, "morning",
                            scope=GROUP_SCOPE) == "06:00"
        # Group admin edits; owner edits too; owner slots untouched.
        ok = mp.handle_pulse_command(
            ctx, "group set morning time 09:00",
            chat_key=GROUP_KEY, actor_id="admin1",
            is_group_admin=True)
        assert ok["ok"] and ok["scope"] == GROUP_SCOPE
        assert mp.slot_time(ctx, "morning",
                            scope=GROUP_SCOPE) == "09:00"
        assert mp.slot_time(ctx, "morning") == "06:00"
        # Group config buttons carry the group prefix.
        payloads = [cb for row in ok["buttons"]
                    for _l, cb in row]
        assert payloads and all(
            cb.startswith("pulse group") for cb in payloads)
        # Group free-text edit flow, admin-armed, member-proof.
        begun = mp.handle_pulse_command(
            ctx, "group edit morning time", chat_key=GROUP_KEY,
            actor_id="admin1", is_group_admin=True)
        assert begun["ok"]
        assert mp.consume_pulse_edit_answer(
            ctx, "23:59", scope=GROUP_SCOPE, chat_key=GROUP_KEY,
            actor_id="member")["status"] == "none"
        applied = mp.consume_pulse_edit_answer(
            ctx, "8:15am", scope=GROUP_SCOPE, chat_key=GROUP_KEY,
            actor_id="admin1")
        assert applied["ok"]
        assert mp.slot_time(ctx, "morning",
                            scope=GROUP_SCOPE) == "08:15"
        assert mp.slot_time(ctx, "morning") == "06:00"


def test_group_run_delivers_to_group_only():
    sent = []

    class _GW:
        def send(self, platform, chat, text, **kw):
            sent.append((platform, chat.key, chat.kind, text))
            return SimpleNamespace(ok=True, message_id="m1")

        def send_file(self, platform, chat, path, **kw):
            sent.append((platform, chat.key, "file", path))
            return SendResult(ok=True, platform="telegram-bot",
                          message_id="f1")

    ctx = _ctx(extras={"gateway": _GW()})
    with patch.object(mp, "_fresh_news_items",
                      return_value=([], {})), \
            patch.object(mp, "_fresh_headlines", return_value=""):
        result = mp.run_slot(ctx, "morning", scope=GROUP_SCOPE)
    assert result["ok"] and result["delivered_text"]
    assert sent and sent[0][1] == GROUP_KEY
    assert sent[0][2] == ChatKind.GROUP
    # No gateway: honest not-delivered, never owner fallback.
    ctx2 = _ctx()
    with patch.object(mp, "_fresh_news_items",
                      return_value=([], {})), \
            patch.object(mp, "_fresh_headlines", return_value=""):
        result2 = mp.run_slot(ctx2, "morning", scope=GROUP_SCOPE)
    assert result2["ok"] and not result2["delivered_text"]
    assert "never rerouted" in result2["delivery_note"]


def test_group_job_payload_carries_scope():
    ctx = _ctx()
    patcher, sched = _no_scheduler()
    captured = {}

    def _ensure(sched_, name, spec, kind, payload, **kw):
        captured.update(name=name, spec=spec, payload=payload,
                        kw=kw)
        return {"status": "created", "id": "j1"}

    with patcher, patch.object(mp, "ensure_job", _ensure):
        out = mp.ensure_slot_job(ctx, "morning", scope=GROUP_SCOPE)
    assert out["scheduled"]
    assert captured["payload"]["args"]["scope"] == GROUP_SCOPE
    assert captured["name"] != mp.PULSE_JOB_NAME


# ── scope / audience matrix ──────────────────────────────────────────

def test_pulse_scope_matrix():
    assert control.command_scope("pulse", "status") == "personal"
    assert control.command_scope("pulse", "group status") == \
        "group_admin"
    assert control.command_scope("pulse", "group edit morning "
                                          "time") == "group_admin"
    assert control.private_reply_required("pulse", "status")
    assert not control.private_reply_required("pulse",
                                              "group status")
    assert control.callback_may_run("pulse group edit morning time")
    assert not control.callback_may_run("pulse edit morning time")
    assert control.callback_may_run("pulse edit morning time",
                                    is_owner=True)
    # Audience matrix: public runs in room for anyone; owner
    # personal runs with private reply; group admin in room;
    # member group-admin denied by gate, not blanket refusal.
    pub = control.command_audience("ping", in_group=True)
    assert pub["may_run"] and pub["reply"] == "room"
    own = control.command_audience("pulse", "status", in_group=True,
                                   is_owner=True)
    assert own["may_run"] and own["reply"] == "private"
    assert own["side_sends"] == "private"
    adm = control.command_audience("pulse", "group set morning "
                                            "time 09:00",
                                   in_group=True,
                                   is_group_admin=True)
    assert adm["may_run"] and adm["reply"] == "room"
    mem = control.command_audience("pulse", "group set morning "
                                            "time 09:00",
                                   in_group=True)
    assert not mem["may_run"] and mem["handler_gate"]
    stranger = control.command_audience("pulse", "status",
                                        in_group=True)
    assert not stranger["may_run"]


def test_route_side_send_matrix():
    group = ChatRef(platform="telegram-bot", chat_id="-100123",
                    kind=ChatKind.GROUP)
    other = ChatRef(platform="telegram-bot", chat_id="-999",
                    kind=ChatKind.GROUP)
    dm = ChatRef(platform="telegram-bot", chat_id="111",
                 kind=ChatKind.DM)

    def frame(kind, tail="", **kw):
        return frame_for_command(
            kind, tail, actor_id="111", origin_chat_key=group.key,
            origin_kind="group", platform="telegram-bot", **kw)

    # Public + group-admin output belongs to the room.
    assert route_side_send(frame("ping"), target_chat_key=group.key,
                           target_kind="group") == "room"
    assert route_side_send(
        frame("pulse", "group status", is_group_admin=True),
        target_chat_key=group.key, target_kind="group") == "room"
    # Owner personal output addressed to the room goes private.
    assert route_side_send(
        frame("pulse", "status", is_owner=True),
        target_chat_key=group.key, target_kind="group") == "private"
    # Foreign room: contained whatever the scope.
    assert route_side_send(frame("ping"),
                           target_chat_key=other.key,
                           target_kind="group") == "contained"
    # DM-addressed always passes; no frame passes.
    assert route_side_send(
        frame("pulse", "status", is_owner=True),
        target_chat_key=dm.key, target_kind="dm") == "room"
    assert route_side_send(None, target_chat_key=group.key,
                           target_kind="group") == "pass"


# ── gateway containment end to end ───────────────────────────────────

class _Adapter:
    def __init__(self):
        self.sent = []
        self.ephemeral = []
        self.files = []

    def send(self, chat, text, **kw):
        self.sent.append((chat.key, chat.kind, text))
        return SendResult(ok=True, platform="telegram-bot",
                          message_id="m1")

    def send_ephemeral(self, chat, user_id, text):
        self.ephemeral.append((chat.key, user_id, text))
        return {"ok": True, "message_id": "e1"}

    def send_file(self, chat, path, **kw):
        self.files.append((chat.key, chat.kind, path))
        return SendResult(ok=True, platform="telegram-bot",
                          message_id="f1")

    def send_media(self, chat, path, **kw):
        self.files.append((chat.key, chat.kind, path))
        return SendResult(ok=True, platform="telegram-bot",
                          message_id="f1")


def _gateway(adapter):
    from nomorals.social.chat.gateway import ChatGateway

    return ChatGateway({"telegram-bot": adapter},
                       durable_outbox=False, max_per_hour=10000)


def test_gateway_personal_side_send_goes_ephemeral_not_room():
    adapter = _Adapter()
    gw = _gateway(adapter)
    group = ChatRef(platform="telegram-bot", chat_id="-100123",
                    kind=ChatKind.GROUP)
    frame = frame_for_command(
        "pulse", "status", actor_id="111",
        origin_chat_key=group.key, origin_kind="group",
        platform="telegram-bot", is_owner=True)
    with handler_audience(frame):
        # Handler side send straight at the group (the old leak).
        result = gw.send("telegram-bot", group,
                         "owner pulse config secret-ish")
    assert result.ok
    assert adapter.sent == []  # nothing posted to the room
    assert adapter.ephemeral == [
        (group.key, "111", "owner pulse config secret-ish")]


def test_gateway_public_side_send_stays_in_room():
    adapter = _Adapter()
    gw = _gateway(adapter)
    group = ChatRef(platform="telegram-bot", chat_id="-100123",
                    kind=ChatKind.GROUP)
    frame = frame_for_command(
        "ping", actor_id="999", origin_chat_key=group.key,
        origin_kind="group", platform="telegram-bot")
    with handler_audience(frame):
        result = gw.send("telegram-bot", group, "pong")
    assert result.ok
    assert adapter.ephemeral == []
    assert any(t == "pong" for _k, _kind, t in adapter.sent)


def test_gateway_foreign_room_contained_to_actor_dm():
    adapter = _Adapter()
    gw = _gateway(adapter)
    group = ChatRef(platform="telegram-bot", chat_id="-100123",
                    kind=ChatKind.GROUP)
    other = ChatRef(platform="telegram-bot", chat_id="-999",
                    kind=ChatKind.GROUP)
    frame = frame_for_command(
        "ping", actor_id="999", origin_chat_key=group.key,
        origin_kind="group", platform="telegram-bot")
    with handler_audience(frame):
        result = gw.send("telegram-bot", other, "room A output")
    assert result.ok
    assert all(k != other.key for k, _kind, _t in adapter.sent)
    assert any(k == "telegram-bot:999" and t == "room A output"
               for k, _kind, t in adapter.sent)


def test_gateway_no_frame_unchanged_and_file_contained():
    adapter = _Adapter()
    gw = _gateway(adapter)
    group = ChatRef(platform="telegram-bot", chat_id="-100123",
                    kind=ChatKind.GROUP)
    # No frame: proactive/scheduled sends behave as before.
    assert gw.send("telegram-bot", group, "scheduled pulse").ok
    assert any(t == "scheduled pulse"
               for _k, _kind, t in adapter.sent)
    frame = frame_for_command(
        "pulse", "config", actor_id="111",
        origin_chat_key=group.key, origin_kind="group",
        platform="telegram-bot", is_owner=True)
    with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False) as f:
        f.write("personal file")
        path = f.name
    try:
        with handler_audience(frame):
            result = gw.send_file("telegram-bot", group, path)
    finally:
        os.unlink(path)
    assert result.ok
    assert all(k != group.key for k, _kind, _p in adapter.files)
    assert any(k == "telegram-bot:111"
               for k, _kind, _p in adapter.files)


def test_department_qa_includes_wave17_checks():
    from nomorals.pulses.department import qa_self_check

    qa = qa_self_check()
    names = {c["check"]: c["ok"] for c in qa["checks"]}
    assert names.get("group-scope-isolated")
    assert names.get("edit-flow-free-text")
    assert names.get("edit-flow-actor-isolation")
    assert qa["ok"], qa["checks"]
