"""Wave 27 builder B: production transport injection seams.

Isolated: fake transports / injected callables only, no sockets, no
credentials, no env inheritance (env is always an explicit dict).
"""
import json

import pytest

from nomorals.platform_gaps import SlashCommand
from nomorals.social.chat.route_router import DuplicateDeliveryError, RouteHealth
from nomorals.social.chat.transport_seams import (
    GAP_WIRING,
    DeliveryUnknown,
    FakeRouteTransport,
    HealthTracker,
    RouteUnsupported,
    SecretRef,
    TransportConfig,
    TransportConfigError,
    TransportPool,
    TransportRefusal,
    TransportUnavailable,
    build_gap_services,
    build_transport_pool,
    classify_reply,
    make_baileys_transport,
    make_discord_transport,
    make_telegram_bot_transport,
    make_telegram_userbot_transport,
    make_wa_cloud_transport,
    make_whatsmeow_transport,
    parse_secret_ref,
    redact_secrets,
    wa_gap_bridge_cmd,
)
from nomorals.social.chat.wave26_adapters import birthday_text_intent, emoji_reaction_intent

RAW_TG_TOKEN = "123456789:" + "A" * 35


# ── config / env / secrets ───────────────────────────────────────────

def test_default_pool_is_all_fake_no_traffic():
    pool = build_transport_pool()
    assert pool.config.mode == "fake"
    assert set(pool.transports) == {
        "wa-whatsmeow", "wa-baileys", "tg-bot", "tg-userbot",
        "discord-bot"}
    assert all(isinstance(t, FakeRouteTransport)
               for t in pool.transports.values())
    assert pool.probe_all()["tg-bot"]["status"] == "ok"


def test_env_config_routes_prefer_endpoints_and_refs():
    cfg = TransportConfig.from_env({
        "NM_TRANSPORT_MODE": "fake",
        "NM_TRANSPORT_ROUTES": "wa-baileys,tg-bot,discord-bot",
        "NM_TRANSPORT_PREFER": "tg-bot,wa-baileys",
        "NM_WA_BAILEYS_HOST": "10.0.0.2", "NM_WA_BAILEYS_PORT": "9001",
        "NM_TG_BOT_TOKEN_REF": "secret://tg-bot",
        "NM_DISCORD_APPLICATION_ID": "42",
        "NM_TG_BOT_USERNAME": "@DevonBot",
        "NM_TRANSPORT_CIRCUIT_FAILURES": "2",
    })
    assert cfg.routes == ("wa-baileys", "tg-bot", "discord-bot")
    assert cfg.prefer[0] == "tg-bot"
    assert cfg.bridge_endpoints["wa-baileys"] == ("10.0.0.2", 9001)
    assert cfg.secret_refs["tg-bot"].ref == "secret://tg-bot"
    assert cfg.tg_bot_username == "DevonBot"
    snap = json.dumps(cfg.snapshot())
    assert "secret://tg-bot" in snap and RAW_TG_TOKEN not in snap


def test_raw_token_env_becomes_reference_without_copying_value():
    cfg = TransportConfig.from_env({"NM_TG_BOT_TOKEN": RAW_TG_TOKEN})
    assert cfg.secret_refs["tg-bot"].ref == "env:NM_TG_BOT_TOKEN"
    assert RAW_TG_TOKEN not in repr(cfg)
    assert RAW_TG_TOKEN not in json.dumps(cfg.snapshot())


def test_raw_credential_where_ref_expected_is_refused():
    with pytest.raises(TransportConfigError, match="raw credential"):
        TransportConfig.from_env({"NM_TG_BOT_TOKEN_REF": RAW_TG_TOKEN})
    with pytest.raises(TransportConfigError):
        parse_secret_ref("hunter2", env_name="X_REF")
    with pytest.raises(TransportConfigError):
        SecretRef(RAW_TG_TOKEN)


def test_bad_env_values_refused():
    for env in ({"NM_TRANSPORT_MODE": "yolo"},
                {"NM_TRANSPORT_ROUTES": "carrier-pigeon"},
                {"NM_WA_BAILEYS_PORT": "99999"},
                {"NM_WA_BAILEYS_PORT": "soon"},
                {"NM_TRANSPORT_TIMEOUT_S": "-1"}):
        with pytest.raises(TransportConfigError):
            TransportConfig.from_env(env)


def test_secret_ref_resolution_is_injected_only():
    ref = SecretRef("env:MY_TOKEN")
    assert ref.resolve(env={"MY_TOKEN": "v"}) == "v"
    assert SecretRef("secret://x").resolve(lambda r: "v2") == "v2"
    with pytest.raises(TransportConfigError, match="no resolver"):
        ref.resolve()
    with pytest.raises(TransportConfigError, match="resolved empty"):
        ref.resolve(env={})


def test_redaction_keys_and_string_shapes():
    dirty = {
        "bot_token": RAW_TG_TOKEN,
        "Authorization": "Bearer abcdefghijklmnop",
        "nested": {"api_key": "k", "text": f"see {RAW_TG_TOKEN} ok"},
        "webhook": "https://discord.com/api/webhooks/123/SECRETpart",
        "url": "https://x.test/?token=abc123&keep=1",
        "plain": "hello",
    }
    clean = redact_secrets(dirty)
    blob = json.dumps(clean)
    assert RAW_TG_TOKEN not in blob and "SECRETpart" not in blob
    assert "abc123" not in blob and "abcdefghijklmnop" not in blob
    assert clean["plain"] == "hello" and "keep=1" in blob
    assert dirty["bot_token"] == RAW_TG_TOKEN  # input untouched


# ── factories: fake default, live refuses without injection ─────────

def test_live_mode_without_injections_names_every_missing_seam():
    cfg = TransportConfig(mode="live")
    with pytest.raises(TransportConfigError) as exc:
        build_transport_pool(cfg)
    msg = str(exc.value)
    for route in ("wa-whatsmeow", "wa-baileys", "tg-bot",
                  "tg-userbot", "discord-bot"):
        assert route in msg
    assert "no socket opened" in msg


def test_each_factory_fake_default_and_live_refusal():
    for factory in (make_baileys_transport, make_whatsmeow_transport,
                    make_wa_cloud_transport,
                    make_telegram_bot_transport,
                    make_telegram_userbot_transport,
                    make_discord_transport):
        assert factory().kind == "fake"
        with pytest.raises(TransportConfigError):
            factory(mode="live")


def test_wa_cloud_live_refusal_names_provisioning():
    with pytest.raises(TransportConfigError, match="not provisioned"):
        make_wa_cloud_transport(mode="live")


def test_unknown_injection_route_refused():
    with pytest.raises(TransportConfigError, match="unknown route"):
        build_transport_pool(injections={"sms": lambda *a: {}})


# ── WA bridge translation ────────────────────────────────────────────

def test_wa_gap_bridge_cmd_translation():
    assert wa_gap_bridge_cmd(
        "wa.send_text", {"chat_id": "1@s.whatsapp.net", "text": "hi",
                         "saved_reply": "/hi"}) == {
        "cmd": "send", "chat": "1@s.whatsapp.net", "text": "hi",
        "saved_reply": "/hi"}
    live = wa_gap_bridge_cmd("wa.live_location.start", {
        "chat_id": "g@g.us",
        "live_location": {"latitude": 1.0, "longitude": 2.0}})
    assert live["cmd"] == "richmsg" and live["kind"] == "live_location"
    assert live["proto_field"] == "liveLocationMessage"
    event = wa_gap_bridge_cmd("wa.group_event.rsvp", {
        "group_id": "g@g.us", "event_id": "e1", "user_id": "u",
        "state": "going"})
    assert event["kind"] == "event" and event["action"] == "rsvp"
    order = wa_gap_bridge_cmd("wa.order_message.status", {
        "chat_id": "c", "order_id": "o1", "status": "shipped"})
    assert order["kind"] == "order" and order["fields"]["status"] \
        == "shipped"
    with pytest.raises(RouteUnsupported, match="named seam"):
        wa_gap_bridge_cmd("wa.flows.open", {"chat_id": "c"})


def test_baileys_injected_send_cmd_receives_bridge_envelope():
    sent = []
    pool = build_transport_pool(
        TransportConfig(routes=("wa-baileys",)),
        injections={"wa-baileys": lambda cmd: sent.append(cmd)
                    or {"ok": True, "message_id": "m1"}})
    result = pool.execute(birthday_text_intent(
        tenant_id="t1", chat_id="123@s.whatsapp.net", text="hb"))
    assert result.ok and result.route_id == "wa-baileys"
    assert sent[0]["cmd"] == "send" and sent[0]["text"] == "hb"
    assert sent[0]["dedupe_key"] and sent[0]["tenant_id"] == "t1"
    assert pool.transports["wa-baileys"].kind == "injected"


def test_whatsmeow_probe_uses_status_verb():
    cmds = []
    transport = make_whatsmeow_transport(
        lambda cmd: cmds.append(cmd) or {"ok": True})
    assert transport.probe()["status"] == "ok"
    assert cmds == [{"cmd": "status"}]


# ── Telegram / Discord translation ───────────────────────────────────

def test_tg_bot_envelope_react_and_media_translation():
    calls = []
    pool = build_transport_pool(
        TransportConfig(routes=("tg-bot",)),
        injections={"tg-bot": lambda m, p: calls.append((m, p))
                    or {"ok": True, "result": {"message_id": 7}}})
    result = pool.execute(emoji_reaction_intent(
        tenant_id="t", platform="telegram", chat_id="99",
        message_id="5", emoji="🎂"))
    assert result.ok
    assert calls[0][0] == "setMessageReaction"
    assert calls[0][1]["reaction"] == [{"type": "emoji", "emoji": "🎂"}]


def test_tg_userbot_gap_verb_unsupported_fails_over_to_bot():
    pool = build_transport_pool(injections={
        "tg-userbot": lambda m, c, a: {"ok": True},
        "tg-bot": lambda m, p: {"ok": True, "result": {"message_id": 3}},
    }, config=TransportConfig(
        routes=("tg-userbot", "tg-bot"),
        prefer=("tg-userbot", "tg-bot")))
    reply = pool.request("telegram", "sendChecklist",
                         {"chat_id": "1", "checklist": {}})
    assert reply["route"] == "tg-bot"


def test_discord_rest_envelope_send_and_react():
    calls = []
    transport = make_discord_transport(
        lambda path, payload: calls.append((path, payload))
        or {"ok": True, "id": "d1"})
    pool = TransportPool({"discord-bot": transport},
                         config=TransportConfig(routes=("discord-bot",)))
    result = pool.execute(birthday_text_intent(
        tenant_id="t", platform="discord", chat_id="555", text="hb"))
    assert result.ok
    assert calls[0] == ("POST /channels/555/messages",
                        {"content": "hb"})


def test_discord_send_media_rest_only_is_unsupported_not_faked():
    transport = make_discord_transport(lambda p, pl: {"ok": True})
    from nomorals.social.chat.wave26_adapters import birthday_cake_sticker_intent, plan
    envelopes, _ = plan(birthday_cake_sticker_intent(
        tenant_id="t", platform="discord", chat_id="5",
        intent={}, sticker_path="/tmp/cake.webp"))
    outcome = transport.send_envelope(envelopes[0])
    assert not outcome.ok and not outcome.retryable
    assert "adapter" in outcome.error


# ── classification / health / circuit ────────────────────────────────

def test_classify_reply_laws():
    assert classify_reply({"ok": True, "id": "x"}).ok
    bare = classify_reply({"ok": False, "error": "chat not found"})
    assert not bare.ok and not bare.retryable
    timeout = classify_reply({"ok": False, "error": "bridge timeout"})
    assert timeout.retryable
    flagged = classify_reply({"ok": False, "error": "whatever",
                              "delivery_unknown": True})
    assert flagged.delivery_unknown and not flagged.retryable
    leaky = classify_reply({"ok": False,
                            "error": f"token {RAW_TG_TOKEN} rejected"})
    assert RAW_TG_TOKEN not in leaky.error


def test_health_circuit_opens_and_recovers_on_evidence():
    now = [100.0]
    tracker = HealthTracker(circuit_failures=2, circuit_cooldown_s=30,
                            clock=lambda: now[0])
    from nomorals.social.chat.route_router import SendOutcome
    assert tracker.health("wa-baileys") is RouteHealth.UNKNOWN
    tracker.record("wa-baileys", SendOutcome(
        ok=False, error="down", retryable=True))
    assert tracker.health("wa-baileys") is RouteHealth.DEGRADED
    tracker.record("wa-baileys", SendOutcome(
        ok=False, error="down", retryable=True))
    assert tracker.health("wa-baileys") is RouteHealth.DOWN
    now[0] += 31
    assert tracker.health("wa-baileys") is RouteHealth.DEGRADED
    tracker.record("wa-baileys", SendOutcome(ok=True), latency_ms=120)
    assert tracker.health("wa-baileys") is RouteHealth.HEALTHY
    snap = tracker.snapshot()["wa-baileys"]
    assert snap["successes"] == 1 and snap["ewma_latency_ms"] == 120


# ── pool failover / dedupe ───────────────────────────────────────────

def test_gap_request_retryable_failover_across_wa_bridges():
    pool = build_transport_pool(
        TransportConfig(routes=("wa-whatsmeow", "wa-baileys")),
        scripts={"wa-whatsmeow": {"wa.send_text": TransportUnavailable(
            "bridge down")}})
    reply = pool.request("whatsapp", "wa.send_text",
                         {"chat_id": "1", "text": "hi"})
    assert reply["route"] == "wa-baileys"
    assert pool.health.health("wa-whatsmeow") is RouteHealth.DEGRADED


def test_gap_request_definitive_refusal_stops_chain():
    pool = build_transport_pool(
        TransportConfig(routes=("wa-whatsmeow", "wa-baileys")),
        scripts={"wa-whatsmeow": {"wa.send_text": TransportRefusal(
            "chat not found")}})
    with pytest.raises(TransportRefusal, match="chat not found"):
        pool.request("whatsapp", "wa.send_text",
                     {"chat_id": "1", "text": "hi"})
    assert pool.transports["wa-baileys"].calls == []


def test_gap_request_all_routes_down_and_failover_off():
    pool = build_transport_pool(
        TransportConfig(routes=("wa-whatsmeow", "wa-baileys"),
                        failover=False),
        scripts={"wa-whatsmeow": {"wa.send_text":
                                  TransportUnavailable("down")}})
    with pytest.raises(TransportUnavailable, match="all whatsapp"):
        pool.request("whatsapp", "wa.send_text",
                     {"chat_id": "1", "text": "hi"})
    assert pool.transports["wa-baileys"].calls == []


def test_gap_dedupe_only_on_explicit_key():
    pool = build_transport_pool(
        TransportConfig(routes=("tg-bot",)))
    payload = {"chat_id": "1", "text": "hi", "dedupe_key": "k1"}
    first = pool.request("telegram", "sendMessage", payload)
    second = pool.request("telegram", "sendMessage", payload)
    assert second.get("deduped") is True
    assert second["id"] == first["id"]
    assert len(pool.transports["tg-bot"].effects) == 1
    # No key: a repeat is a legit second send, never suppressed.
    pool.request("telegram", "sendMessage", {"chat_id": "1"})
    pool.request("telegram", "sendMessage", {"chat_id": "1"})
    assert len(pool.transports["tg-bot"].effects) == 3


def test_gap_delivery_unknown_parks_key_and_refuses_retry():
    pool = build_transport_pool(
        TransportConfig(routes=("tg-bot", "tg-userbot")),
        scripts={"tg-bot": {"sendMessage": DeliveryUnknown("lost ack")}})
    payload = {"chat_id": "1", "dedupe_key": "k-unknown"}
    with pytest.raises(DeliveryUnknown):
        pool.request("telegram", "sendMessage", payload)
    with pytest.raises(DuplicateDeliveryError, match="uncertain"):
        pool.request("telegram", "sendMessage", payload)


def test_envelope_execute_exactly_once_and_tenant_isolation():
    pool = build_transport_pool(
        TransportConfig(routes=("wa-whatsmeow", "wa-baileys")))
    intent = birthday_text_intent(
        tenant_id="tenant-a", chat_id="123@s.whatsapp.net", text="hb")
    first = pool.execute(intent)
    second = pool.execute(intent)
    assert first.ok and second.deduped
    total_effects = sum(len(t.effects)
                        for t in pool.transports.values())
    assert total_effects == 1
    other = birthday_text_intent(
        tenant_id="tenant-b", chat_id="123@s.whatsapp.net", text="hb")
    assert pool.execute(other).ok
    assert sum(len(t.effects) for t in pool.transports.values()) == 2


def test_envelope_failover_retryable_only():
    pool = build_transport_pool(
        TransportConfig(routes=("wa-whatsmeow", "wa-baileys")),
        scripts={"wa-whatsmeow": {"send": {"ok": False,
                                           "error": "timeout",
                                           "retryable": True}}})
    result = pool.execute(birthday_text_intent(
        tenant_id="t", chat_id="123@s.whatsapp.net", text="hb"))
    assert result.ok and result.route_id == "wa-baileys"
    assert [a.route_id for a in result.attempts] == [
        "wa-whatsmeow", "wa-baileys"]


def test_circuit_open_route_excluded_from_plan():
    pool = build_transport_pool(
        TransportConfig(routes=("wa-whatsmeow", "wa-baileys"),
                        circuit_failures=1))
    from nomorals.social.chat.route_router import SendOutcome
    pool.health.record("wa-whatsmeow", SendOutcome(
        ok=False, error="down", retryable=True))
    assert pool.health_map()["wa-whatsmeow"] is RouteHealth.DOWN
    result = pool.execute(birthday_text_intent(
        tenant_id="t", chat_id="123@s.whatsapp.net", text="hb"))
    assert result.ok and result.route_id == "wa-baileys"
    assert pool.transports["wa-whatsmeow"].calls == []


def test_recorded_calls_are_redacted():
    pool = build_transport_pool(TransportConfig(routes=("tg-bot",)))
    pool.request("telegram", "sendMessage",
                 {"chat_id": "1", "bot_token": RAW_TG_TOKEN,
                  "text": f"leak {RAW_TG_TOKEN}"})
    blob = json.dumps([c.detail for c in
                       pool.transports["tg-bot"].calls])
    assert RAW_TG_TOKEN not in blob
    assert RAW_TG_TOKEN not in json.dumps(pool.describe())


def test_sqlite_dedupe_path_config(tmp_path):
    cfg = TransportConfig(routes=("tg-bot",),
                          dedupe_path=str(tmp_path / "ledger.db"))
    pool = build_transport_pool(cfg)
    payload = {"chat_id": "1", "dedupe_key": "durable-1"}
    pool.request("telegram", "sendMessage", payload)
    pool2 = build_transport_pool(cfg)
    reply = pool2.request("telegram", "sendMessage", payload)
    assert reply.get("deduped") is True
    assert pool2.transports["tg-bot"].effects == []


# ── platform-gap wiring over the pool ────────────────────────────────

def test_gap_services_wired_over_fake_pool_top_rows():
    services = build_gap_services(env={
        "NM_DISCORD_APPLICATION_ID": "42",
        "NM_TG_BOT_USERNAME": "DevonBot"})
    wa, tg, dc = services.whatsapp, services.telegram, services.discord
    # WA: quick replies + automation + live location + event + order
    wa.create_saved_reply("/hi", "Hello {name}")
    assert wa.send_saved_reply("1@s.whatsapp.net", "/hi",
                               {"name": "A"})["message_id"]
    wa.configure_automation(greeting_message="welcome",
                            away_message="away")
    assert wa.handle_inbound("2@s.whatsapp.net", now=0.0,
                             first_contact=True)
    session = wa.start_live_location("g@g.us", 6.5, 3.3, now=100.0)
    wa.update_live_location(session.session_id, 6.6, 3.4, now=110.0)
    wa.stop_live_location(session.session_id)
    event = wa.create_event("g@g.us", "Party", 2000.0)
    wa.rsvp_event(event.event_id, "u1", "going")
    cart = wa.cart_for("1@s.whatsapp.net")
    cart.add("p1", "Cake", 500, 2)
    order = wa.checkout_cart("1@s.whatsapp.net")
    assert order.total_minor == 1000
    # TG: checklist + effect + protected/link-preview send + suggested
    assert tg.send_checklist(1, "Todo", ["a"])["message_id"]
    tg.register_effect("fire", "5104841245755180586")
    assert tg.send_with_effect(1, "boom", "fire")["message_id"]
    assert tg.send_text(1, "quiet", protect_content=True)["message_id"]
    # DC: slash sync + components-capable route object
    dc.register_command(SlashCommand("ping", "Ping"))
    assert dc.sync_commands()["synced"] == 1
    # Everything rode fake transports; wiring implemented rows
    # are the promoted catalog rows (59 at wave 42, 97 after the
    # wave-43/45+ promotions), the rest honest partials with
    # live proof owed on every row either way.
    assert all(t.kind == "fake"
               for t in services.pool.transports.values())
    assert {w.status for w in services.wiring} == \
        {"partial", "implemented"}
    assert sum(w.status == "implemented"
               for w in services.wiring) == 97
    assert all(w.live_owed for w in services.wiring)
    assert len(GAP_WIRING) >= 24
    methods = [c.verb for t in services.pool.transports.values()
               for c in t.calls]
    assert "wa.live_location.start" in methods
    assert "sendChecklist" in methods
    assert "PUT /applications/42/commands" in methods


def test_gap_services_over_injected_legs_translate_to_real_verbs():
    wa_cmds, tg_calls, dc_calls = [], [], []
    services = build_gap_services(
        config=TransportConfig(
            routes=("wa-baileys", "tg-bot", "discord-bot"),
            discord_application_id="42"),
        injections={
            "wa-baileys": lambda cmd: wa_cmds.append(cmd)
            or {"ok": True, "message_id": "w1"},
            "tg-bot": lambda m, p: tg_calls.append((m, p))
            or {"ok": True, "result": {"message_id": 9}},
            "discord-bot": lambda path, payload: dc_calls.append(
                (path, payload)) or {"ok": True, "id": "d1"},
        })
    services.whatsapp.create_saved_reply("/hi", "Hello")
    services.whatsapp.send_saved_reply("1@s.whatsapp.net", "/hi")
    services.whatsapp.start_live_location("g@g.us", 6.5, 3.3, now=0.0)
    services.telegram.send_checklist(1, "Todo", ["a"])
    services.discord.register_command(SlashCommand("ping", "Ping"))
    services.discord.sync_commands()
    assert wa_cmds[0]["cmd"] == "send"
    assert wa_cmds[1]["cmd"] == "richmsg"
    assert wa_cmds[1]["kind"] == "live_location"
    assert tg_calls[0][0] == "sendChecklist"
    assert dc_calls[0][0] == "PUT /applications/42/commands"
    # Wired code-side (partial or promoted-implemented): live
    # proof is owed on every row, named — never claimed proven.
    assert all(w.live_owed for w in GAP_WIRING)
    described = services.describe()
    assert described["wiring"][0]["status"] in (
        "partial", "implemented")
    assert described["wiring"][0]["live_owed"]


def test_gap_wiring_covers_wave26_rows():
    ids = {w.feature_id for w in GAP_WIRING}
    for expected in ("wa.business_quick_replies", "wa.live_location",
                     "wa.group_events", "wa.catalog_cart_orders",
                     "tg.checklists", "tg.message_effects",
                     "tg.suggested_posts", "dc.slash_commands",
                     "dc.automod", "dc.webhooks", "dc.forum_channels"):
        assert expected in ids
