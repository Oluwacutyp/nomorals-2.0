"""Wave 32: real probe runner adapters + server wiring.

Pins the deployment side wave 31 left owed: runners over the
existing sparks tick / bound interactive registry / gateway
observer funnel / claim-before-deliver ledger, registered in
``api/server`` from deployment env config.  Fake transports
only, socket-guarded — nothing here proves anything live; the
phone corroboration with Stephanie is still owed.
"""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.probe_runners import (
    _classify_probe_send,
    build_probe_runners,
    probe_runner_config,
)
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, SendResult
from nomorals.social.chat.interactive import InteractiveRegistry
from nomorals.social.chat.notification_ledger import NotificationLedger, deliver_pending_sparks

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "LIVE_PROOF_CAMPAIGN.md"
WA_GROUP = "whatsapp:120363000000000000@g.us"
WA_CHAT = "whatsapp:111@s.whatsapp.net"
MEMBER = "111@s.whatsapp.net"


@pytest.fixture(autouse=True)
def socket_guard(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError(
            "socket use attempted in wave-32 probe runner tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


class FakeGateway:
    """Gateway-shaped fake transport: observer funnel + send
    verdicts with per-send buttons_form, tap scheduling."""

    def __init__(self, *, form_by_requested=None,
                 bridge_program="gobridge/1.0.0", tap=True,
                 tap_sender=MEMBER):
        self.adapters = {"whatsapp": SimpleNamespace(
            bridge_program=bridge_program, port=8787)}
        self.in_obs: list = []
        self.out_obs: list = []
        self.sent: list = []
        self.form_by_requested = (
            {"quick": "interactive", "list": "list"}
            if form_by_requested is None else form_by_requested)
        self.tap = tap
        self.tap_sender = tap_sender
        self._tapped = False

    def add_inbound_observer(self, fn):
        self.in_obs.append(fn)
        return lambda: self.in_obs.remove(fn)

    def add_outbound_observer(self, fn):
        self.out_obs.append(fn)
        return lambda: self.out_obs.remove(fn)

    def emit_inbound(self, message):
        for fn in list(self.in_obs):
            fn(message)

    def send(self, platform, chat, text, *, buttons=None,
             buttons_form="", parse_mode="", durable=None, **kw):
        self.sent.append({
            "platform": platform, "chat": chat, "text": text,
            "buttons": buttons, "buttons_form": buttons_form,
            "kw": kw})
        result = SendResult(
            ok=True, platform=platform,
            message_id=f"m{len(self.sent)}",
            buttons_form=self.form_by_requested.get(
                buttons_form, ""))
        for fn in list(self.out_obs):
            fn(platform, chat, text, buttons=buttons,
               result=result,
               system_notification=bool(
                   kw.get("system_notification")),
               notification_class=str(
                   kw.get("notification_class") or ""))
        if buttons and self.tap:
            wire = buttons[0][0][1]
            tap_id = f"tap-{len(self.sent)}"

            def _tap(wire=wire, tap_id=tap_id):
                time.sleep(0.05)
                self.emit_inbound(ChatMessage(
                    chat=chat, incoming=True, text="/" + wire,
                    sender_id=self.tap_sender, message_id=tap_id))

            threading.Thread(target=_tap, daemon=True).start()
        return result


def _ctx(**kw):
    return SimpleNamespace(settings=None, db=None, **kw)


# ── config / wiring ──────────────────────────────────────────────


def test_unconfigured_probes_get_no_runner_and_name_missing_env():
    runners = build_probe_runners(_ctx(), env={})
    assert runners.sparks is None
    assert runners.buttons is None
    assert runners.start_bot is None
    assert runners.wiring["sparks"]["missing_env"] == [
        "NM_PROBE_SPARKS_GROUP"]
    assert runners.wiring["buttons"]["missing_env"] == [
        "NM_PROBE_BUTTONS_CHAT"]
    assert runners.wiring["start-bot"]["missing_env"] == [
        "NM_PROBE_START_DM_ID"]
    assert not any(v["runner_configured"]
                   for v in runners.wiring.values())


def test_wiring_report_never_carries_configured_destinations():
    env = {"NM_PROBE_SPARKS_GROUP": WA_GROUP,
           "NM_PROBE_BUTTONS_CHAT": WA_CHAT,
           "NM_PROBE_START_DM_ID": "999888777"}
    runners = build_probe_runners(_ctx(), env=env)
    assert all(v["runner_configured"]
               for v in runners.wiring.values())
    blob = repr(runners.wiring)
    assert WA_GROUP not in blob
    assert "999888777" not in blob
    assert probe_runner_config(env).start_platform == "telegram-bot"


# ── sparks runner over the real tick ─────────────────────────────


def _surface(tmp_path, keys):
    from nomorals.social.chat.group_surface import GroupStore, GroupSurface

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    now = time.time()
    for key in keys:
        surface.update_settings(key, economy_enabled=True)
        claim = dict(surface.store.settings(key)["system_claim"])
        claim["designated"] = True
        surface.update_settings(key, system_claim=claim)
        surface.store.group(key)["members"] = {
            "2348011111111@s.whatsapp.net": {
                "name": "Ada", "username": "",
                "message_count": 5, "last_seen": now - 3600,
                "joined_ts": now - 86400, "left_ts": None},
            "2348022222222@s.whatsapp.net": {
                "name": "Bola", "username": "",
                "message_count": 5, "last_seen": now - 3600,
                "joined_ts": now - 86400, "left_ts": None},
        }
        cfg = dict(surface.economy_claim_cfg(key))
        cfg["public_bot_username"] = "DevonPublicBot"
        surface.update_settings(key, economy_claims=cfg)
    surface.store.save()
    return surface


def test_sparks_runner_real_tick_scoped_to_test_group(tmp_path):
    other = "whatsapp:120363999999999999@g.us"
    surface = _surface(tmp_path, [WA_GROUP, other])
    gw = FakeGateway(tap=False)
    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": WA_GROUP},
        gateway=gw, surface=surface,
        ledger=NotificationLedger(str(tmp_path / "l.db")))
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    assert ack["triggered"] is True
    assert ack["aggregate_summaries"] == 1
    assert ack["duplicates"] == 0
    assert ack["own_account_bulk_dm"] == 0
    assert ack["phone_exposed"] is False
    assert ack["pending_queued"] == 2
    assert ack["start_bot_button"] is True
    assert ack["personal_cards_sent"] == 0
    # only_groups: the sibling group was never touched
    assert {s["chat"].chat_id for s in gw.sent} == {
        "120363000000000000@g.us"}


def test_sparks_runner_counts_duplicates_bulk_and_phone():
    def tick(*, send, **kw):
        group = ChatRef(platform="whatsapp",
                        chat_id="120363000000000000@g.us",
                        kind=ChatKind.GROUP)
        dm = ChatRef(platform="whatsapp", chat_id=MEMBER,
                     kind=ChatKind.DM)
        send("whatsapp", group, "summary call +234 801 111 1111",
             buttons=[[("Start bot",
                        "https://t.me/Bot?start=sparks")]])
        send("whatsapp", group, "summary again")
        send("whatsapp", dm, "personal")
        send("whatsapp", dm, "personal again")
        return {"groups": 1, "dm_pending": 0}

    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": WA_GROUP},
        gateway=FakeGateway(tap=False), surface=object(),
        tick=tick)
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    # First leg sent 2 summaries; the fresh re-tick leg sent the
    # same again — duplicates count across BOTH legs.
    assert ack["aggregate_summaries"] == 2
    assert ack["retick_performed"] is True
    assert ack["retick_new_sends"] == 4
    assert ack["duplicates"] == 6  # 3 excess summaries + 3 excess DMs
    assert ack["own_account_bulk_dm"] == 2
    assert ack["phone_exposed"] is True
    assert ack["start_bot_button"] is True
    assert ack["personal_cards_sent"] == 2


def test_sparks_runner_no_gateway_is_honest_zeros():
    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": WA_GROUP},
        surface=object())
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    assert ack["triggered"] is False
    assert ack["aggregate_summaries"] == 0


# ── buttons runner ───────────────────────────────────────────────


def _buttons(gw, **env_extra):
    env = {"NM_PROBE_BUTTONS_CHAT": WA_CHAT, **env_extra}
    return build_probe_runners(
        _ctx(), env=env, gateway=gw,
        registry=InteractiveRegistry())


def test_buttons_runner_native_both_kinds_tap_dispatches_once():
    gw = FakeGateway()
    ack = _buttons(gw).buttons(("quick_reply", "list"), 2.0)
    assert ack["sent"] is True and ack["render"] == "native"
    assert ack["route"] == "whatsmeow"
    assert ack["tap_received"] is True
    assert ack["dispatched_once"] is True
    assert ack["duplicate_dispatches"] == 0
    assert ack["kinds_tapped"] == ["list", "quick_reply"]
    assert ack["unresolved_sends"] == 0
    for kind in ("quick_reply", "list"):
        block = ack["kind_blocks"][kind]
        assert block["sent"] is True
        assert block["classification"] == "delivered"
        assert block["tap_received"] is True
        assert block["dispatched_once"] is True
    # each card rode its authored form, direct (not durable)
    assert [s["buttons_form"] for s in gw.sent] == ["quick", "list"]
    # bound wire ids, never a bare command
    for s in gw.sent:
        assert s["buttons"][0][0][1].startswith("ix:")
    assert gw.in_obs == []  # observer unsubscribed


def test_buttons_runner_numbered_fallback_is_not_native():
    gw = FakeGateway(form_by_requested={"quick": "text",
                                        "list": "text"})
    ack = _buttons(gw).buttons(("quick_reply", "list"), 2.0)
    assert ack["sent"] is True
    assert ack["render"] == "numbered"
    assert ack["tap_received"] is True


def test_buttons_runner_unknown_form_and_baileys_route():
    gw = FakeGateway(form_by_requested={},
                     bridge_program="baileys-bridge/1.0")
    ack = _buttons(gw).buttons(("quick_reply",), 2.0)
    assert ack["render"] == "unknown"
    assert ack["route"] == "baileys"


def test_buttons_runner_no_tap_times_out_honestly():
    gw = FakeGateway(tap=False)
    ack = _buttons(gw).buttons(("quick_reply", "list"), 0.2)
    assert ack["sent"] is True
    assert ack["render"] == "native"
    assert ack["tap_received"] is False
    assert ack["dispatched_once"] is False
    assert "kind_tapped" not in ack


def test_buttons_runner_other_member_tap_refused():
    gw = FakeGateway(tap_sender="222@s.whatsapp.net")
    ack = _buttons(gw).buttons(("quick_reply",), 2.0)
    assert ack["tap_received"] is True
    assert ack["dispatched_once"] is False
    assert ack["duplicate_dispatches"] == 0


# ── start-bot runner ─────────────────────────────────────────────


def _start_runners(tmp_path, gw):
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    runners = build_probe_runners(
        _ctx(),
        env={"NM_PROBE_START_DM_ID": "999",
             "NM_PUBLIC_BOT_USERNAME": "DevonPublicBot"},
        gateway=gw, ledger=ledger, surface=object())
    return runners, ledger


def _run_start(runners, gw, ledger, *, payload="sparks",
               deliver=True, menu=True):
    out: dict = {}
    thread = threading.Thread(
        target=lambda: out.update(
            runners.start_bot("await_start", 3.0)), daemon=True)
    thread.start()
    deadline = time.time() + 2
    while not gw.in_obs and time.time() < deadline:
        time.sleep(0.01)
    chat = ChatRef(platform="telegram-bot", chat_id="999",
                   kind=ChatKind.DM)
    gw.emit_inbound(ChatMessage(
        chat=chat, incoming=True, text=f"/start {payload}",
        sender_id="999", message_id="s1"))
    if deliver:
        deliver_pending_sparks(
            ledger, dm_id="999",
            send=lambda plat, c, text, **kw: gw.send(
                plat, c, text, **kw))
    if menu:
        gw.send("telegram-bot", chat, "menu")
    thread.join(4)
    return out


def test_start_bot_runner_pending_delivers_and_menu(tmp_path):
    gw = FakeGateway(tap=False)
    runners, ledger = _start_runners(tmp_path, gw)
    ledger.queue_pending(
        person_key="p1", dm_id="999", group_scope="telegram:-1",
        event_keys=["id:e1"], text="your sparks card")
    ack = _run_start(runners, gw, ledger)
    assert ack == {"bypass_attempted_by_runner": False,
                   "bypass_observed_deployment_wide": "unknown",
                   "start_received": True,
                   "deep_link_valid": True,
                   "pending_delivered": 1,
                   "menu_dispatched": True,
                   "unresolved_sends": 0}
    assert gw.in_obs == [] and gw.out_obs == []
    # second /start: nothing re-delivers
    ack2 = _run_start(runners, gw, ledger)
    assert ack2["pending_delivered"] == 0
    assert ack2["start_received"] is True
    assert ack2["menu_dispatched"] is True


def test_start_bot_runner_no_start_and_bad_payload(tmp_path):
    gw = FakeGateway(tap=False)
    runners, ledger = _start_runners(tmp_path, gw)
    ack = runners.start_bot("await_start", 0.2)
    assert ack["start_received"] is False
    assert ack["pending_delivered"] == 0
    assert ack["bypass_attempted_by_runner"] is False
    ack = _run_start(runners, gw, ledger, payload="hello",
                     deliver=False)
    assert ack["start_received"] is True
    assert ack["deep_link_valid"] is False


# ── gateway observer funnel + form plumbing ──────────────────────


class _Adapter:
    name = "whatsapp"
    bridge_program = "gobridge/1.0.0"
    port = 8787

    def __init__(self):
        self.sent = []

    def send(self, chat, text, *, buttons=None, buttons_form="",
             reply_to="", **kw):
        self.sent.append((chat, text, buttons, buttons_form))
        return SendResult(ok=True, platform="whatsapp",
                          message_id="m1",
                          buttons_form="interactive"
                          if buttons_form == "quick" else "list")


def test_gateway_observers_and_buttons_form_forwarding():
    from nomorals.social.chat.gateway import ChatGateway

    adapter = _Adapter()
    gw = ChatGateway({"whatsapp": adapter},
                     owner_sender_ids={"999"})
    order: list[str] = []
    gw.add_inbound_observer(lambda m: order.append("observer"))

    def _boom(message):
        raise RuntimeError("observer bug")

    gw.add_inbound_observer(_boom)  # fail-open, never eats intake
    gw._inbound = lambda m: order.append("handler")
    chat = ChatRef(platform="whatsapp", chat_id=MEMBER,
                   kind=ChatKind.DM)
    gw._on_inbound(ChatMessage(
        chat=chat, incoming=True, text="hi", sender_id="999",
        message_id="i1"))
    assert order == ["observer", "handler"]

    outbound: list = []
    gw.add_outbound_observer(
        lambda platform, c, text, **kw: outbound.append(kw))
    result = gw.send(
        "whatsapp", chat, "card",
        buttons=[[("Tap", "ix:tok:probe_quick")]],
        buttons_form="quick", durable=False, ordered=False)
    assert result.ok and result.buttons_form == "interactive"
    assert adapter.sent[0][3] == "quick"
    assert outbound and outbound[0]["result"] is result
    assert result.to_dict()["buttons_form"] == "interactive"


def test_whatsapp_authored_form_outranks_account_preference():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
    adapter._buttons_form_pref = "text"
    buttons = [[("Tap", "ix:tok:a")]]
    assert adapter._buttons_requested_form(buttons) == "text"
    assert adapter._buttons_requested_form(
        buttons, override="quick") == "quick"
    assert adapter._buttons_requested_form(
        buttons, override="list") == "list"
    assert adapter._buttons_wire_fields(
        buttons, override="list")["buttons_style"] == "list"
    assert "buttons_style" not in adapter._buttons_wire_fields(
        buttons, override="quick")


# ── server registration ──────────────────────────────────────────


def _clean_probe_env(monkeypatch):
    for name in ("NM_PROBE_SPARKS_GROUP", "NM_PROBE_BUTTONS_CHAT",
                 "NM_PROBE_BUTTONS_MEMBER", "NM_PROBE_START_DM_ID",
                 "NM_PROBE_START_PLATFORM",
                 "LIVE_PROOF_SPARKS_BEARER",
                 "LIVE_PROOF_BUTTONS_BEARER",
                 "LIVE_PROOF_START_BOT_BEARER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NM_PROBE_MIN_INTERVAL_S", "0")


def test_server_registers_runners_from_deployment_env(monkeypatch):
    from nomorals.api.server import APIServer

    _clean_probe_env(monkeypatch)
    monkeypatch.setenv("NM_PROBE_BUTTONS_CHAT", WA_CHAT)
    monkeypatch.setenv("LIVE_PROOF_BUTTONS_BEARER", "fake-bearer")
    gw = FakeGateway()
    context = _ctx(extras={"gateway": gw})
    server = APIServer(context, token="owner-token")
    assert server.probe_runner_wiring["buttons"][
        "runner_configured"] is True
    assert server.probe_runner_wiring["sparks"][
        "missing_env"] == ["NM_PROBE_SPARKS_GROUP"]
    assert server.probe_wiring["buttons"][
        "runner_wired_at_registration"] is True
    principal = server.resolve_principal("Bearer fake-bearer")
    status, ack = server.dispatch(
        "POST", "/probe/buttons",
        {"probe": "whatsapp-buttons",
         "kinds": ["quick_reply", "list"], "timeout_s": 2},
        {}, principal=principal)
    assert status == 200 and ack["ok"] is True
    assert ack["render"] == "native"
    assert ack["route"] == "whatsmeow"
    assert ack["dispatched_once"] is True


def test_server_unconfigured_probe_stays_503(monkeypatch):
    from nomorals.api.server import APIServer

    _clean_probe_env(monkeypatch)
    monkeypatch.setenv("LIVE_PROOF_SPARKS_BEARER", "fake-bearer")
    server = APIServer(_ctx(), token="owner-token")
    assert server.probe_wiring["sparks"][
        "runner_wired_at_registration"] is False
    principal = server.resolve_principal("Bearer fake-bearer")
    status, ack = server.dispatch(
        "POST", "/probe/sparks",
        {"probe": "sparks-exactly-once",
         "probe_event_id": "probe-0123456789abcdef"},
        {}, principal=principal)
    assert status == 503
    assert ack["error_code"] == "runner_not_wired"


def test_docs_pin_deployment_config_and_honest_gates():
    text = DOC.read_text()
    for needle in ("NM_PROBE_SPARKS_GROUP",
                   "NM_PROBE_BUTTONS_CHAT",
                   "NM_PROBE_BUTTONS_MEMBER",
                   "NM_PROBE_START_DM_ID",
                   "NM_NOTIFICATION_LEDGER_PATH",
                   "allow_userbot_dm",
                   "summary_cooldown_s",
                   "no real traffic",
                   "Still owed"):
        assert needle in text, needle



# ── claim 3: classify before ok ──────────────────────────────────


@pytest.mark.parametrize("result,expected", [
    (SendResult(ok=True, platform="whatsapp", message_id="m1"), "delivered"),
    (SendResult(ok=True, platform="whatsapp",
                message_id="deduped:delivery_unknown_escalated"),
     "suppressed:delivery_unknown_escalated"),
    (SendResult(ok=True, platform="whatsapp", message_id="deduped:already_delivered"),
     "suppressed:already_delivered"),
    (SendResult(ok=True, platform="whatsapp", message_id="deduped:"),
     "suppressed:unknown_reason"),
    ({"ok": True, "delivery_unknown": True}, "delivery_unknown"),
    ({"ok": True, "queued": True}, "queued"),
    ({"ok": False, "error": "boom"}, "failed"),
    (True, "delivered"),
    (False, "failed"),
])
def test_classify_probe_send_before_ok(result, expected):
    assert _classify_probe_send(result) == expected


def test_sparks_runner_deduped_unknown_excluded_from_sends():
    class DedupedGateway(FakeGateway):
        def send(self, platform, chat, text, **kw):
            return SendResult(
                ok=True, platform=platform,
                message_id="deduped:delivery_unknown_escalated")

    def tick(*, send, **kw):
        group = ChatRef(platform="whatsapp",
                        chat_id="120363000000000000@g.us",
                        kind=ChatKind.GROUP)
        send("whatsapp", group, "summary",
             buttons=[[("Start bot",
                        "https://t.me/Bot?start=sparks")]])
        return {"groups": 1, "dm_pending": 0, "ready_members": 2}

    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": WA_GROUP},
        gateway=DedupedGateway(tap=False), surface=object(),
        tick=tick)
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    assert ack["aggregate_summaries"] == 0
    assert ack["personal_cards_sent"] == 0
    assert ack["unresolved_sends"] == 2  # both legs
    assert ack["stand_down_already_delivered"] == 0
    assert ack["start_bot_button"] is False


def test_buttons_runner_deduped_ok_card_not_sent():
    class DedupedGateway(FakeGateway):
        def send(self, platform, chat, text, **kw):
            return SendResult(
                ok=True, platform=platform,
                message_id="deduped:queued_escalated",
                buttons_form="list")

    ack = _buttons(DedupedGateway(tap=False)).buttons(
        ("list",), 0.2)
    assert ack["sent"] is False
    assert ack["unresolved_sends"] == 1
    assert ack["kind_blocks"]["list"]["sent"] is False
    assert ack["kind_blocks"]["list"]["classification"] == \
        "suppressed:queued_escalated"


def test_buttons_runner_zero_result_builds_kind_blocks():
    # Unusable chat: zero result, but per-kind blocks for the
    # requested kinds (failed/sent=false), never an empty dict
    # the route would read as malformed.
    ack = _buttons(FakeGateway(),
                   NM_PROBE_BUTTONS_CHAT="telegram:123").buttons(
        ("quick_reply", "list"), 0.2)
    assert ack["sent"] is False
    assert ack["unresolved_sends"] == 0
    assert set(ack["kind_blocks"]) == {"quick_reply", "list"}
    for block in ack["kind_blocks"].values():
        assert block["sent"] is False
        assert block["classification"] == "failed"
        assert block["render"] == ""
