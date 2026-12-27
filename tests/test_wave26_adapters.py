"""Wave 26: bridge/transport adapters for the wave-25 departments.

Pins: complete honest capability matrix (wa_routes verdicts read,
not re-decided; richmsg claims never promoted past partial),
department intent/spec -> bridge envelope translation for stickers/
themes/audiosticker/birthdays/richmsg over Baileys/whatsmeow/Cloud
+ Telegram/Discord equivalents, exactly-once dedupe (tenant-scoped)
with failover only on retryable failure, degraded fallbacks only on
opt-in and labelled, named seams instead of fabricated assets/JIDs,
department transport adapters plugging into the wave-25 protocols,
and the new bridge verbs' presence/shape in JS + Go source.
Fake transport only -- no real traffic, no credentials.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from nomorals.social.chat import wa_routes
from nomorals.social.chat import wave26_adapters as a
from nomorals.social.chat.route_router import (
    DuplicateDeliveryError,
    NoRouteError,
    RouteHealth,
    SendOutcome,
)

ROOT = Path(__file__).resolve().parent.parent
GROUP = "120363000000000000@g.us"
DM = "15551234567@s.whatsapp.net"
CHANNEL = "120363000000000001@newsletter"


def sticker_intent(**kw):
    kw.setdefault("tenant_id", "tenant-a")
    kw.setdefault("target", {"remoteJid": GROUP, "id": "PARENT1",
                             "participant": DM, "fromMe": False})
    kw.setdefault("payload", {"remoteJid": GROUP,
                              "associationType": 11})
    kw.setdefault("sticker_path", "/tmp/cake.webp")
    return a.sticker_reaction_intent(**kw)


# ── matrix honesty ────────────────────────────────────────────────────


def test_matrix_complete_and_honest():
    assert a.matrix_errors() == ()
    assert len(a.capability_matrix()) == len(a.INTENTS) * 6
    for cell in a.capability_matrix():
        assert cell.evidence.strip()
        if cell.support is not a.Support.SUPPORTED:
            assert cell.remedy.strip(), cell


def test_wa_verdicts_come_from_wa_routes():
    # One matrix, no second opinion: sticker_react grades are
    # wa_routes' grades, cell for cell.
    for route in ("wa-baileys", "wa-whatsmeow", "wa-cloud"):
        assert a.capability_cell(
            "stickers.sticker_reaction", route).support is \
            wa_routes.cell_for("sticker_react", route).support
        assert a.capability_cell(
            "richmsg.poll", route).support is \
            wa_routes.cell_for("polls", route).support


def test_richmsg_claims_never_promoted_past_partial():
    # Catalog provenance is unverified; only kinds riding existing
    # bridge verbs (poll/location/contact/document) or the official
    # Cloud template shape may read supported on WhatsApp.
    allowed = {"richmsg.poll", "richmsg.location",
               "richmsg.contact", "richmsg.document",
               "richmsg.template"}
    for intent in a.INTENTS:
        if not intent.startswith("richmsg.") or intent in allowed:
            continue
        for route in ("wa-baileys", "wa-whatsmeow"):
            assert a.capability_cell(intent, route).support \
                is not a.Support.SUPPORTED, (intent, route)


def test_theme_and_cloud_truth():
    assert a.capability_cell("themes.chat_theme", "wa-cloud").support \
        is a.Support.UNSUPPORTED
    assert a.capability_cell("themes.chat_theme", "discord-bot").support \
        is a.Support.UNSUPPORTED
    # Unverified, not supported: verb exists, proto/live proof owed.
    assert a.capability_cell("themes.chat_theme", "wa-baileys").support \
        is a.Support.UNVERIFIED
    assert a.capability_cell(
        "audiosticker.sound_sticker", "wa-cloud").support \
        is a.Support.UNSUPPORTED


# ── stickers ──────────────────────────────────────────────────────────


def test_sticker_reaction_envelope_baileys():
    env = a.translate(sticker_intent(), "wa-baileys")
    assert env.verb == "sticker_react"
    assert env.support is a.Support.PARTIAL
    cmd = env.bridge_cmd
    assert cmd["cmd"] == "sticker_react"
    assert cmd["chat"] == GROUP
    assert cmd["association_type"] == 11
    assert cmd["key"] == {"remoteJid": GROUP, "id": "PARENT1",
                          "fromMe": False, "participant": DM}
    assert cmd["path"] == "/tmp/cake.webp"
    assert cmd["dedupe_key"] == env.dedupe_key
    assert cmd["tenant_id"] == "tenant-a"
    assert a.validate_bridge_cmd(cmd) == ()


def test_sticker_reaction_whatsmeow_unverified_gate():
    with pytest.raises(a.CapabilityRefusal, match="unverified"):
        a.translate(sticker_intent(), "wa-whatsmeow")
    env = a.translate(sticker_intent(), "wa-whatsmeow",
                      allow_unverified=True)
    assert env.verb == "sticker_react"


def test_sticker_reaction_cloud_refused_then_degraded_emoji():
    intent = sticker_intent()
    with pytest.raises(a.CapabilityRefusal):
        a.translate(intent, "wa-cloud")
    # Cloud is also unprovisioned; degraded form needs a provisioned
    # route, so the refusal names provisioning first.  The degraded
    # emoji form itself is pinned via Discord/TG below and via the
    # executor plan on WhatsApp routes.
    intent2 = sticker_intent(fallback_emoji="🎂")
    envelopes, rejected = a.plan(intent2, allow_degraded=True)
    assert envelopes and envelopes[0].route_id == "wa-baileys"
    assert "wa-cloud" in rejected


def test_sticker_reaction_unresolved_channel_refused():
    with pytest.raises(a.CapabilityRefusal) as exc:
        a.sticker_reaction_intent(
            tenant_id="t", target={"channel_code": "abc123"},
            payload={}, sticker_path="/tmp/s.webp")
    assert exc.value.seam == "channel_resolution"


def test_sticker_reaction_needs_asset():
    intent = sticker_intent(sticker_path="")
    with pytest.raises(a.CapabilityRefusal) as exc:
        a.translate(intent, "wa-baileys")
    assert exc.value.seam == "sticker_asset"


def test_emoji_reaction_and_channel_annotate_verbs():
    env = a.translate(a.emoji_reaction_intent(
        tenant_id="t", chat_id=GROUP, message_id="M1", emoji="🎂",
        chat_kind="group"), "wa-whatsmeow")
    assert env.bridge_cmd["cmd"] == "react"
    assert env.support is a.Support.SUPPORTED

    env = a.translate(a.channel_annotate_intent(
        tenant_id="t", channel_jid=CHANNEL, server_id="42",
        emoji="🔥"), "wa-baileys")
    assert env.bridge_cmd == {
        **env.bridge_cmd, "cmd": "channel_react",
        "chat": CHANNEL, "server_id": "42", "emoji": "🔥"}

    env = a.translate(a.channel_annotate_intent(
        tenant_id="t", channel_jid=CHANNEL, server_id="42",
        sticker_path="/tmp/s.webp"), "wa-baileys")
    assert env.bridge_cmd["cmd"] == "sticker_react"
    assert env.bridge_cmd["server_id"] == "42"


def test_sticker_reaction_telegram_discord_degrade_labelled():
    intent = sticker_intent(platform="telegram", chat_id="-1001",
                            chat_kind="group", fallback_emoji="🎂")
    env = a.translate(intent, "tg-bot")
    assert env.verb == "react"
    assert env.degraded_from == "stickers.sticker_reaction"
    assert env.warnings

    intent = sticker_intent(platform="discord", chat_id="999",
                            chat_kind="group")
    env = a.translate(intent, "discord-bot")
    assert env.verb == "send_media"
    assert env.degraded_from == "stickers.sticker_reaction"


# ── themes ────────────────────────────────────────────────────────────


def theme_intent(**kw):
    from nomorals.themes.models import ThemeSetting
    kw.setdefault("tenant_id", "tenant-a")
    kw.setdefault("chat_id", GROUP)
    kw.setdefault("setting", ThemeSetting(
        setting_timestamp_ms=1700000000000, clear_theme=True))
    return a.chat_theme_intent(**kw)


def test_chat_theme_envelope_carries_spec_and_wire():
    intent = theme_intent()
    with pytest.raises(a.CapabilityRefusal, match="unverified"):
        a.translate(intent, "wa-whatsmeow")
    env = a.translate(intent, "wa-whatsmeow", allow_unverified=True)
    assert env.verb == "chat_theme"
    assert env.bridge_cmd["spec"]["protocolMessage"]["type"] == 34
    assert env.bridge_cmd["wire_hex"]
    assert a.validate_bridge_cmd(env.bridge_cmd) == ()
    assert any("sent-unverified" in w for w in env.warnings)


def test_chat_theme_cloud_and_discord_refused():
    with pytest.raises(a.CapabilityRefusal):
        a.translate(theme_intent(), "wa-cloud", allow_unverified=True)
    intent = theme_intent(platform="discord", chat_id="999",
                          chat_kind="group")
    with pytest.raises(a.CapabilityRefusal, match="unsupported"):
        a.translate(intent, "discord-bot", allow_unverified=True)


def test_theme_transport_adapter_plugs_into_department():
    fake = a.FakeTransport()
    adapter = a.ThemeTransportAdapter(
        a.AdapterExecutor(fake), tenant_id="tenant-a",
        allow_unverified=True)
    from nomorals.themes.models import ThemeSetting
    from nomorals.themes.wire import setting_to_spec
    setting = ThemeSetting(setting_timestamp_ms=1, clear_theme=True)
    receipt = adapter.send_theme(GROUP, b"\x62\x02\x10\x22",
                                 setting_to_spec(setting))
    assert receipt
    assert fake.effects[0].verb == "chat_theme"
    assert fake.effects[0].tenant_id == "tenant-a"


# ── audiosticker ──────────────────────────────────────────────────────


def test_sound_sticker_rides_send_media_field26_path():
    intent = a.sound_sticker_intent(
        tenant_id="t", chat_id=GROUP, sticker_path="/tmp/s.webp",
        audio_path="/tmp/a.ogg", audio_seconds=3.0,
        session_id="sess1", proto_sha256="ab" * 32,
        chat_kind="group")
    for route in ("wa-baileys", "wa-whatsmeow"):
        env = a.translate(intent, route)
        assert env.verb == "send_media"
        assert env.bridge_cmd["media_kind"] == "sticker"
        assert env.bridge_cmd["audio_path"] == "/tmp/a.ogg"
        assert a.validate_bridge_cmd(env.bridge_cmd) == ()


def test_sound_sticker_bytes_need_materializer_seam():
    with pytest.raises(a.CapabilityRefusal) as exc:
        a.sound_sticker_intent(tenant_id="t", chat_id=GROUP)
    assert exc.value.seam == "media_materializer"


def test_sound_sticker_telegram_two_step_degraded():
    intent = a.sound_sticker_intent(
        tenant_id="t", chat_id="-1001", sticker_path="/tmp/s.webp",
        audio_path="/tmp/a.ogg", platform="telegram",
        chat_kind="group")
    env = a.translate(intent, "tg-bot")
    assert env.degraded_from == "audiosticker.sound_sticker"
    assert len(env.steps) == 2
    assert env.steps[1]["args"]["media_kind"] == "voice"


def test_audiosticker_transport_adapter_materializes():
    from nomorals.audiosticker.session import Principal
    fake = a.FakeTransport()
    materializer = a.DictMaterializer()
    adapter = a.AudioStickerTransportAdapter(
        a.AdapterExecutor(fake), materializer=materializer)
    principal = Principal(tenant_id="tenant-a", user_id="u1",
                          chat_id=GROUP)
    ref = adapter.send_audio_sticker(
        principal, b"proto-bytes", b"webp-bytes", b"ogg-bytes",
        "sess-9")
    assert ref
    env = fake.effects[0]
    assert env.bridge_cmd["path"].startswith("materialized://")
    assert env.bridge_cmd["audio_path"].endswith(".ogg")
    assert env.bridge_cmd["proto_sha256"]
    assert len(materializer.store) == 2
    # Same session retry dedupes (idempotency key = session).
    adapter.send_audio_sticker(
        principal, b"proto-bytes", b"webp-bytes", b"ogg-bytes",
        "sess-9")
    assert len(fake.effects) == 1


# ── birthdays ─────────────────────────────────────────────────────────


def test_birthday_wish_and_cake_hooks():
    from nomorals.birthdays.intents import cake_reaction_intent, cake_sticker_intent
    wish = a.birthday_text_intent(
        tenant_id="t", chat_id=DM, text="Happy birthday! 🎂")
    env = a.translate(wish, "wa-whatsmeow")
    assert env.bridge_cmd["cmd"] == "send"
    assert env.support is a.Support.SUPPORTED

    cake = cake_reaction_intent(tenant_id="t", contact_id="c1",
                                message_id="M9")
    intent = a.birthday_cake_reaction_intent(
        tenant_id="t", chat_id=DM, intent=cake)
    env = a.translate(intent, "wa-baileys")
    assert env.bridge_cmd["cmd"] == "react"
    assert env.bridge_cmd["emoji"] == "🎂"

    hook = cake_sticker_intent(tenant_id="t", contact_id="c1")
    intent = a.birthday_cake_sticker_intent(
        tenant_id="t", chat_id=DM, intent=hook)
    with pytest.raises(a.CapabilityRefusal) as exc:
        a.translate(intent, "wa-whatsmeow")
    assert exc.value.seam == "sticker_asset"
    env = a.translate(intent, "wa-whatsmeow", allow_degraded=True)
    assert env.degraded_from == "birthdays.cake_sticker"
    assert env.bridge_cmd["text"] == "🎂🎉"


def test_birthday_cake_reaction_without_target_degrades_only_opt_in():
    from nomorals.birthdays.intents import cake_reaction_intent
    cake = cake_reaction_intent(tenant_id="t", contact_id="c1")
    intent = a.birthday_cake_reaction_intent(
        tenant_id="t", chat_id=DM, intent=cake)
    with pytest.raises(a.CapabilityRefusal) as exc:
        a.translate(intent, "wa-baileys")
    assert exc.value.seam == "target_message"
    env = a.translate(intent, "wa-baileys", allow_degraded=True)
    assert env.bridge_cmd["text"] == "🎂"
    assert env.degraded_from == "birthdays.cake_reaction"


def test_birthday_transport_adapter_hooks_dedupe_units():
    from nomorals.birthdays.intents import cake_reaction_intent
    from nomorals.birthdays.transport import OutboundMessage
    fake = a.FakeTransport()
    adapter = a.BirthdayTransportAdapter(a.AdapterExecutor(fake))
    msg = OutboundMessage(
        tenant_id="tenant-a", channel="dm", recipient_id=DM,
        text="Happy birthday!",
        intent={"intent": "birthday.wish",
                "reaction": cake_reaction_intent(
                    tenant_id="tenant-a", contact_id="c1",
                    message_id="M9")},
        idempotency_key="wish-2026-c1")
    ref = adapter.send(msg)
    assert ref
    assert [e.verb for e in fake.effects] == ["send", "react"]
    # Retry of the whole wish: both units dedupe, no second effect.
    adapter.send(msg)
    assert len(fake.effects) == 2


# ── richmsg ───────────────────────────────────────────────────────────


def rich_spec(kind):
    from nomorals.richmsg import core
    builders = {
        "request_payment": lambda: core.build_request_payment(
            amount_minor=1000, currency="BRL", request_from=DM),
        "order": lambda: core.build_order(
            order_id="o1", title="Cake", item_count=1,
            total_minor=5000, currency="USD", seller_jid=DM),
        "product": lambda: core.build_product_card(
            product_id="p1", name="Cake", price_minor=5000,
            currency="USD"),
        "interactive": lambda: core.build_interactive_buttons(
            body="Pick", buttons=[{"id": "a", "text": "A"},
                                  {"id": "b", "text": "B"}]),
        "list": lambda: core.build_list_message(
            title="Menu", button_text="Open",
            sections=[{"title": "S", "rows": [
                {"id": "r1", "title": "Row"}]}]),
        "template": lambda: core.build_template_message(
            template_name="hello_world", language="en",
            params=["Ana"]),
        "location": lambda: core.build_location(
            lat=6.5244, lon=3.3792, name="Lagos"),
        "live_location": lambda: core.build_live_location(
            lat=6.5, lon=3.3),
        "contact": lambda: core.build_contact(
            display_name="Ana", phone="+15551234567"),
        "poll": lambda: core.build_poll(
            question="Cake?", options=["Yes", "No"]),
        "event": lambda: core.build_event(
            name="Party", start_ts=1893456000.0),
        "document": lambda: core.build_document(
            file_name="menu.pdf", mimetype="application/pdf"),
    }
    return builders[kind]()


@pytest.mark.parametrize("kind,verb", [
    ("poll", "send_poll"), ("location", "send_location"),
    ("contact", "send_contact"), ("interactive", "send"),
    ("list", "send"), ("request_payment", "richmsg"),
    ("order", "richmsg"), ("product", "richmsg"),
    ("template", "richmsg"), ("event", "richmsg"),
    ("live_location", "richmsg"),
])
def test_richmsg_wa_translation(kind, verb):
    intent = a.richmsg_intent(
        tenant_id="t", chat_id=GROUP, spec=rich_spec(kind),
        chat_kind="group")
    env = a.translate(intent, "wa-baileys")
    assert env.verb == verb
    assert a.validate_bridge_cmd(env.bridge_cmd) == (), env.bridge_cmd


def test_richmsg_payment_label_preserved_and_kind_gated():
    intent = a.richmsg_intent(
        tenant_id="t", chat_id=DM, spec=rich_spec("request_payment"))
    env = a.translate(intent, "wa-whatsmeow")
    note = env.bridge_cmd["fields"]["noteMessage"]["conversation"]
    assert "TEST / NOT A REAL PAYMENT REQUEST" in note
    assert env.bridge_cmd["proto_field"] == "requestPaymentMessage"
    assert "unverified" in env.bridge_cmd["provenance"]


def test_richmsg_send_payment_and_stripped_label_refused():
    with pytest.raises(a.CapabilityRefusal, match="spec-only"):
        a.richmsg_intent(tenant_id="t", chat_id=DM,
                         spec={"kind": "send_payment", "fields": {}})
    spec = rich_spec("request_payment")
    spec["fields"]["noteMessage"]["conversation"] = "pay me"
    with pytest.raises(Exception, match="label"):
        a.richmsg_intent(tenant_id="t", chat_id=DM, spec=spec)


def test_richmsg_document_needs_path_seam():
    intent = a.richmsg_intent(
        tenant_id="t", chat_id=DM, spec=rich_spec("document"))
    with pytest.raises(a.CapabilityRefusal) as exc:
        a.translate(intent, "wa-baileys")
    assert exc.value.seam == "media_materializer"
    intent = a.richmsg_intent(
        tenant_id="t", chat_id=DM, spec=rich_spec("document"),
        document_path="/tmp/menu.pdf")
    env = a.translate(intent, "wa-baileys")
    assert env.bridge_cmd["media_kind"] == "document"


def test_richmsg_contact_phone_from_vcard_waid():
    intent = a.richmsg_intent(
        tenant_id="t", chat_id=DM, spec=rich_spec("contact"))
    env = a.translate(intent, "wa-baileys")
    assert env.bridge_cmd["phone"] == "15551234567"
    assert env.bridge_cmd["name"] == "Ana"


def test_richmsg_telegram_parity_and_discord_degrade():
    intent = a.richmsg_intent(
        tenant_id="t", chat_id="-1001", platform="telegram",
        chat_kind="group", spec=rich_spec("poll"))
    env = a.translate(intent, "tg-bot")
    assert env.verb == "sendPoll"

    intent = a.richmsg_intent(
        tenant_id="t", chat_id="-1001", platform="telegram",
        chat_kind="group", spec=rich_spec("request_payment"))
    env = a.translate(intent, "tg-bot")
    assert env.verb == "sendInvoice"
    assert "TEST" in env.bridge_cmd["args"]["title"]

    intent = a.richmsg_intent(
        tenant_id="t", chat_id="999", platform="discord",
        chat_kind="group", spec=rich_spec("interactive"))
    env = a.translate(intent, "discord-bot")
    assert env.degraded_from == "richmsg.interactive"
    assert "1. A" in env.bridge_cmd["args"]["text"]

    intent = a.richmsg_intent(
        tenant_id="t", chat_id="999", platform="discord",
        chat_kind="group", spec=rich_spec("request_payment"))
    with pytest.raises(a.CapabilityRefusal, match="unsupported"):
        a.translate(intent, "discord-bot")


def test_richmsg_transport_adapter():
    fake = a.FakeTransport()
    adapter = a.RichMsgTransportAdapter(
        a.AdapterExecutor(fake), tenant_id="tenant-a")
    receipt = adapter.send_rich(GROUP, rich_spec("poll"),
                                idempotency_key="poll-1")
    assert receipt["ok"] and receipt["route"] in (
        "wa-baileys", "wa-whatsmeow")
    adapter.send_rich(GROUP, rich_spec("poll"),
                      idempotency_key="poll-1")
    assert len(fake.effects) == 1


# ── planning, exactly-once, failover ──────────────────────────────────


def test_plan_capability_grade_beats_preference():
    # whatsmeow cake sticker is supported, Baileys partial: even
    # preferring Baileys, whatsmeow ranks first.
    from nomorals.birthdays.intents import cake_sticker_intent
    intent = a.birthday_cake_sticker_intent(
        tenant_id="t", chat_id=DM,
        intent=cake_sticker_intent(tenant_id="t", contact_id="c"),
        sticker_path="/tmp/cake.webp")
    envelopes, _ = a.plan(intent, prefer=("wa-baileys",))
    assert envelopes[0].route_id == "wa-whatsmeow"
    assert envelopes[0].support is a.Support.SUPPORTED


def test_plan_health_and_explain():
    intent = a.emoji_reaction_intent(
        tenant_id="t", chat_id=GROUP, message_id="M1", emoji="🔥",
        chat_kind="group")
    info = a.explain_plan(
        intent, health={"wa-whatsmeow": RouteHealth.DOWN})
    assert [r["route"] for r in info["ranked"]] == ["wa-baileys"]
    assert info["rejected"]["wa-whatsmeow"] == "route down/cooldown"
    assert "wa-cloud" in info["rejected"]


def test_executor_exactly_once_and_tenant_isolation():
    fake = a.FakeTransport()
    executor = a.AdapterExecutor(fake)
    intent = a.emoji_reaction_intent(
        tenant_id="tenant-a", chat_id=GROUP, message_id="M1",
        emoji="🎂", chat_kind="group", idempotency_key="k1")
    first = executor.execute(intent)
    second = executor.execute(intent)
    assert first.ok and second.ok and second.deduped
    assert len(fake.effects) == 1
    # Same key, different tenant: a different send, never suppressed.
    other = a.emoji_reaction_intent(
        tenant_id="tenant-b", chat_id=GROUP, message_id="M1",
        emoji="🎂", chat_kind="group", idempotency_key="k1")
    assert other.dedupe_key != intent.dedupe_key
    assert executor.execute(other).ok
    assert len(fake.effects) == 2


def test_executor_failover_only_on_retryable():
    intent = a.emoji_reaction_intent(
        tenant_id="t", chat_id=GROUP, message_id="M1", emoji="🎂",
        chat_kind="group")
    fake = a.FakeTransport(script={
        "wa-whatsmeow": SendOutcome(
            ok=False, error="socket reset", retryable=True)})
    result = a.AdapterExecutor(fake).execute(intent)
    assert result.ok and result.route_id == "wa-baileys"
    assert [x.route_id for x in result.attempts] == [
        "wa-whatsmeow", "wa-baileys"]

    fake = a.FakeTransport(script={
        "wa-whatsmeow": {"ok": False, "error": "not an admin"}})
    result = a.AdapterExecutor(fake).execute(intent)
    assert not result.ok
    assert len(result.attempts) == 1  # definitive: no failover
    assert "definitive refusal" in result.error


def test_executor_delivery_unknown_parks_key():
    intent = a.emoji_reaction_intent(
        tenant_id="t", chat_id=GROUP, message_id="M1", emoji="🎂",
        chat_kind="group", idempotency_key="ambig-1")
    fake = a.FakeTransport(script={
        "wa-whatsmeow": SendOutcome(
            ok=False, error="timeout", retryable=True,
            delivery_unknown=True)})
    executor = a.AdapterExecutor(fake)
    result = executor.execute(intent)
    assert not result.ok and result.uncertain
    assert len(result.attempts) == 1  # failover withheld
    with pytest.raises(DuplicateDeliveryError):
        executor.execute(intent)


def test_executor_no_route_releases_key():
    intent = theme_intent(platform="discord", chat_id="999",
                          chat_kind="group")
    executor = a.AdapterExecutor(a.FakeTransport())
    with pytest.raises(NoRouteError):
        executor.execute(intent)
    # Key released: a later attempt is a fresh claim, not a
    # duplicate-delivery refusal.
    with pytest.raises(NoRouteError):
        executor.execute(intent)


def test_fake_transport_bridge_side_dedupe():
    fake = a.FakeTransport()
    env = a.translate(sticker_intent(), "wa-baileys")
    first = fake(env)
    second = fake(env)
    assert first.message_id == second.message_id
    assert len(fake.calls) == 2 and len(fake.effects) == 1


def test_cross_platform_only_when_named():
    intent = a.birthday_text_intent(
        tenant_id="t", chat_id=DM, text="hi")
    envelopes, _ = a.plan(intent)
    assert {e.platform for e in envelopes} == {"whatsapp"}
    envelopes, _ = a.plan(
        intent, platforms=("whatsapp", "telegram", "discord"))
    assert {e.platform for e in envelopes} == {
        "whatsapp", "telegram", "discord"}


def test_tenant_required():
    with pytest.raises(a.AdapterError, match="tenant"):
        a.emoji_reaction_intent(
            tenant_id="", chat_id=DM, message_id="M1", emoji="🎂")


def test_sticker_transport_adapter_protocol():
    fake = a.FakeTransport()
    adapter = a.StickerTransportAdapter(
        a.AdapterExecutor(fake), tenant_id="tenant-a")

    class Target:
        remote_jid = GROUP
        message_id = "PARENT1"
        participant = DM
        from_me = False
        channel_code = None

        class surface:
            value = "group"

    receipt = adapter.send_sticker_reaction(
        Target(), {"associationType": 11}, b"webp",
        idempotency_key="seq-1")
    assert receipt["ok"]
    assert fake.effects[0].verb == "sticker_react"
    receipt = adapter.send_emoji_reaction(
        Target(), {"reactionMessage": {"text": "🎂"}},
        idempotency_key="seq-2")
    assert receipt["ok"]
    assert fake.effects[1].verb == "react"


# ── bridge source: verbs exist in JS + Go, gates named ────────────────


def test_bridge_verbs_wired_in_js_and_go():
    js = (ROOT / "bridge" / "whatsapp-wave26.mjs").read_text()
    bridge_js = (ROOT / "bridge" / "whatsapp-bridge.mjs").read_text()
    go = (ROOT / "bridge" / "gobridge" / "wave26.go").read_text()
    go_dispatch = (ROOT / "bridge" / "gobridge"
                   / "messages.go").read_text()
    for verb in ("sticker_react", "chat_theme", "richmsg"):
        assert verb in js and verb in go
        assert f'case "{verb}"' in go_dispatch
    assert "handleWave26Command" in bridge_js
    # Proto gates refuse in words on both rungs; no silent drops.
    assert "associatedChildMessage" in js
    assert "chatThemeSetting" in js
    assert "associatedChildMessage" in go
    assert "chatThemeSetting" in go
    assert "dedupe" in js and "dedupe" in go


def test_js_wave26_module_behaviour():
    script = """
import register, {validateWave26Cmd, buildRichMessageContent}
  from './bridge/whatsapp-wave26.mjs';
const errs = validateWave26Cmd({cmd:'sticker_react', chat:'1@g.us',
  association_type:7});
if (errs.length < 2) throw new Error('validation too lax');
const content = buildRichMessageContent({kind:'order',
  fields:{orderId:'o1', total_minor:5}});
if (content.orderMessage.total_minor) throw new Error('helper key leaked');
const replies = [];
let sends = 0;
const handler = register({
  getSocket: () => ({waUploadToServer: async () => {},
    relayMessage: async () => { sends++; }}),
  reply: (s, id, o) => replies.push(o), log: () => {},
  proto: {Message: {fieldsArray: [{name: 'associatedChildMessage'}],
    ProtocolMessage: {fieldsArray: []}}},
  generateWAMessageContent: async () => ({stickerMessage: {}}),
  generateWAMessageFromContent: async (c, content) =>
    ({key: {id: 'Y'}, message: content}),
});
const req = {id: '1', cmd: 'sticker_react', chat: '1@g.us',
  message_id: 'M', association_type: 11, media_ref: 'ref',
  key: {remoteJid: '1@g.us', id: 'M'}, dedupe_key: 'k1',
  client_message_id: 'CID'};
await handler(null, req);
await handler(null, req);
if (sends !== 1) throw new Error('dedupe failed: ' + sends);
if (!replies[1].deduped) throw new Error('second reply not deduped');
// Proto-absent theme refuses, sends nothing.
const theme = {id: '2', cmd: 'chat_theme', chat: '1@g.us',
  spec: {protocolMessage: {type: 34,
    chatThemeSetting: {clearTheme: true}}}};
await handler(null, theme);
if (replies[2].ok || sends !== 1) throw new Error('theme gate failed');
console.log('wave26-js-ok');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "wave26-js-ok" in proc.stdout
