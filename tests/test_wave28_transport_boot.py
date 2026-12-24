"""Wave 28 builder B: transport injections bound at production boot.

Isolated: recording fake adapters only -- no sockets, no credential
values, env always an explicit dict (runtime test monkeypatches
os.environ).  Fake is the default even with adapters present; live
binds from those adapters and refuses missing seams by name.
"""
import json
from types import SimpleNamespace

import pytest

from nomorals.social.chat.base import SendResult
from nomorals.social.chat.transport_seams import (
    FakeRouteTransport,
    RouteUnsupported,
    TransportConfigError,
    build_boot_transport,
    classify_reply,
    injections_from_adapters,
    wa_route_for_adapter,
)

SENTINEL = "sentinel-credential-value-never-copied"


class FakeWA:
    def __init__(self, port=8787, program="gobridge/1.0.0"):
        self.host, self.port = "127.0.0.1", port
        self.bridge_program = program
        self.token = SENTINEL
        self.cmds = []

    def _send_cmd(self, cmd, timeout=25.0):
        self.cmds.append(dict(cmd))
        return {"ok": True, "id": f"wa-{len(self.cmds)}"}


class FakeBot:
    def __init__(self):
        self.token = SENTINEL
        self._bot_username = "DevonBot"
        self.calls = []

    def _api(self, method, **params):
        self.calls.append((method, params))
        if method == "getMe":
            return {"id": 7, "username": "DevonBot"}
        return {"message_id": 11}


class FakeUserbot:
    def __init__(self, running=True):
        self.running = running
        self.sent = []

    def send(self, chat, text, reply_to=""):
        self.sent.append(("send", chat.chat_id, text))
        return SendResult(ok=True, platform="telegram", message_id="5")

    def react(self, chat, message_id, emoji):
        self.sent.append(("react", chat.chat_id, message_id, emoji))
        return SendResult(ok=True, platform="telegram",
                          message_id=message_id)

    def send_media(self, chat, media, caption="", reply_to=""):
        self.sent.append(("media", chat.chat_id, media.path, media.kind))
        return SendResult(ok=True, platform="telegram", message_id="6")

    def edit_message(self, chat, message_id, text):
        return {"ok": True, "message_id": message_id}

    def health(self):
        return {"running": self.running, "name": "telegram"}


class FakeDiscord(FakeUserbot):
    def health(self):
        return {"connected": self.running, "name": "discord"}


class FakeDiscordRest(FakeDiscord):
    def __init__(self):
        super().__init__()
        self.rest = []

    def rest_call(self, method_path, payload):
        self.rest.append((method_path, dict(payload)))
        return {"ok": True, "id": "dc-1"}


def all_adapters():
    return {"whatsapp": FakeWA(), "telegram-bot": FakeBot(),
            "telegram": FakeUserbot(), "discord": FakeDiscord()}


LIVE = {"NM_TRANSPORT_MODE": "live"}


# ── fake default: adapters present, nothing bound, nothing called ────

def test_fake_default_binds_nothing_and_calls_nothing():
    adapters = all_adapters()
    boot = build_boot_transport(adapters, env={})
    assert boot.mode == "fake" and boot.bound_routes == ()
    assert set(boot.available_routes) == {
        "wa-whatsmeow", "tg-bot", "tg-userbot", "discord-bot"}
    assert all(isinstance(t, FakeRouteTransport)
               for t in boot.pool.transports.values())
    # gap services constructed at boot, over the fake pool
    assert boot.gap_services.whatsapp is not None
    assert boot.gap_services.telegram is not None
    assert boot.gap_services.discord is not None
    assert boot.gap_services.missing_platforms == ()
    probes = boot.probe()
    assert all(p["status"] == "ok" for p in probes["probes"].values())
    # no adapter leg was touched by construction or probing
    assert adapters["whatsapp"].cmds == []
    assert adapters["telegram-bot"].calls == []
    assert adapters["telegram"].sent == []
    assert adapters["discord"].sent == []
    assert SENTINEL not in json.dumps(boot.health())


def test_dry_run_forces_fake_even_when_live_requested():
    adapters = all_adapters()
    boot = build_boot_transport(adapters, env=dict(LIVE), dry_run=True)
    assert boot.mode == "fake" and boot.bound_routes == ()
    assert any("dry_run" in n for n in boot.notes)
    assert adapters["telegram-bot"].calls == []


# ── live: bind from existing adapters ────────────────────────────────

def test_live_derives_routes_and_binds_every_leg():
    adapters = all_adapters()
    boot = build_boot_transport(adapters, env=dict(LIVE))
    assert boot.mode == "live"
    assert set(boot.bound_routes) == {
        "wa-whatsmeow", "tg-bot", "tg-userbot", "discord-bot"}
    assert boot.sources["wa-whatsmeow"] == "whatsapp._send_cmd"
    assert boot.sources["tg-bot"] == "telegram-bot._api"
    assert "adapter_call" in boot.sources["tg-userbot"]
    assert "no rest_call" in boot.sources["discord-bot"]
    # secret refs only -- adapter-bound references, no values
    refs = boot.config.secret_refs
    assert refs["tg-bot"].ref == "secret://adapter/telegram-bot"
    assert refs["discord-bot"].ref == "secret://adapter/discord"
    assert boot.config.tg_bot_username == "DevonBot"
    assert boot.config.bridge_endpoints["wa-whatsmeow"] == \
        ("127.0.0.1", 8787)
    assert SENTINEL not in json.dumps(boot.health())
    # gap services ride the bound legs
    boot.gap_services.whatsapp.create_saved_reply("/hi", "hello there")
    boot.gap_services.whatsapp.send_saved_reply(
        "123@s.whatsapp.net", "/hi")
    assert adapters["whatsapp"].cmds[-1]["cmd"] == "send"
    boot.gap_services.telegram.send_checklist(
        chat_id=42, title="todo", task_texts=["a"])
    assert adapters["telegram-bot"].calls[-1][0] == "sendChecklist"
    # Discord gap REST verbs: no rest leg on the stock adapter --
    # named route-unsupported, never faked through adapter_call
    with pytest.raises(RouteUnsupported, match="rest_call"):
        boot.pool.request("discord", "GET /guilds/1/audit-logs", {})
    assert adapters["discord"].sent == []


def test_live_probe_wiring_per_route():
    adapters = all_adapters()
    boot = build_boot_transport(adapters, env=dict(LIVE))
    probes = boot.probe()["probes"]
    assert probes["wa-whatsmeow"]["status"] == "ok"
    assert adapters["whatsapp"].cmds == [{"cmd": "status"}]
    assert probes["tg-bot"]["status"] == "ok"
    assert adapters["telegram-bot"].calls == [("getMe", {})]
    # userbot/discord probe = adapter health, no traffic of our own
    assert probes["tg-userbot"]["status"] == "ok"
    assert probes["discord-bot"]["status"] == "ok"
    health = boot.health()
    assert health["pool"]["health"]["tg-bot"]["last_probe"] == "ok"


def test_live_userbot_and_discord_adapter_call_translation():
    adapters = all_adapters()
    boot = build_boot_transport(adapters, env=dict(LIVE))
    userbot = boot.pool.transports["tg-userbot"]
    out = userbot.request  # gap verbs stay Bot-API-only on userbot
    with pytest.raises(RouteUnsupported):
        out("sendChecklist", {})
    from nomorals.social.chat.wave26_adapters import emoji_reaction_intent
    result = boot.pool.execute(emoji_reaction_intent(
        tenant_id="t1", chat_id="42", message_id="9", emoji="🔥",
        platform="telegram"))
    assert result.ok
    # tg-bot is preferred for telegram; userbot leg direct:
    send = injections_from_adapters(adapters)["tg-userbot"]["adapter_call"]
    assert send("send", "42", {"text": "yo"})["ok"]
    assert send("react", "42", {"message_id": "9", "emoji": "🔥"})["ok"]
    assert send("send_media", "42",
                {"path": "/tmp/x.ogg", "media_kind": "voice"})["ok"]
    with pytest.raises(RouteUnsupported, match="set_chat_wallpaper"):
        send("set_chat_wallpaper", "42", {})
    discord = injections_from_adapters(adapters)["discord-bot"]
    assert discord["adapter_call"](
        "send", "chan1", {"text": "hi"})["ok"]
    assert adapters["discord"].sent[-1] == ("send", "chan1", "hi")


def test_baileys_rung_from_program_and_port():
    assert wa_route_for_adapter(FakeWA(port=8788, program="")) == \
        "wa-baileys"
    assert wa_route_for_adapter(
        FakeWA(port=9999, program="baileys-bridge/2")) == "wa-baileys"
    assert wa_route_for_adapter(FakeWA()) == "wa-whatsmeow"
    boot = build_boot_transport(
        {"whatsapp": FakeWA(port=8788, program="node-baileys")},
        env=dict(LIVE))
    assert boot.bound_routes == ("wa-baileys",)
    assert boot.gap_services.missing_platforms == (
        "telegram", "discord")
    assert boot.gap_services.telegram is None


def test_discord_rest_leg_when_adapter_exposes_it():
    adapters = {"discord": FakeDiscordRest()}
    boot = build_boot_transport(adapters, env=dict(LIVE))
    assert "rest_call" in boot.sources["discord-bot"]
    reply = boot.pool.request(
        "discord", "GET /guilds/1/audit-logs", {})
    assert reply["ok"]
    assert adapters["discord"].rest[-1][0] == \
        "GET /guilds/1/audit-logs"
    probes = boot.probe()["probes"]
    assert probes["discord-bot"]["status"] == "ok"


def test_personal_bot_fallback_and_gated_preference():
    personal = FakeBot()
    boot = build_boot_transport(
        {"telegram-personal": personal}, env=dict(LIVE))
    assert boot.sources["tg-bot"] == "telegram-personal._api"
    gated = FakeBot()
    boot = build_boot_transport(
        {"telegram-personal": personal, "telegram-bot": gated},
        env=dict(LIVE))
    assert boot.sources["tg-bot"] == "telegram-bot._api"


# ── live refusals: missing named, nothing silently fake ─────────────

def test_live_explicit_routes_missing_refuses_by_name():
    adapters = {"telegram-bot": FakeBot()}
    with pytest.raises(TransportConfigError) as exc:
        build_boot_transport(adapters, env={
            **LIVE, "NM_TRANSPORT_ROUTES": "tg-bot,wa-cloud,discord-bot"})
    msg = str(exc.value)
    assert "wa-cloud" in msg and "discord-bot" in msg
    assert "no socket opened" in msg
    assert adapters["telegram-bot"].calls == []


def test_live_explicit_subset_routes_ok():
    boot = build_boot_transport(
        all_adapters(),
        env={**LIVE, "NM_TRANSPORT_ROUTES": "tg-bot,wa-whatsmeow"})
    assert set(boot.bound_routes) == {"tg-bot", "wa-whatsmeow"}
    assert boot.gap_services.missing_platforms == ("discord",)


def test_live_no_adapters_refuses_naming_every_seam():
    with pytest.raises(TransportConfigError) as exc:
        build_boot_transport({"local": object()}, env=dict(LIVE))
    msg = str(exc.value)
    for seam in ("send_cmd", "api_call", "adapter_call", "rest_call"):
        assert seam in msg


def test_live_adapter_without_seam_named_unusable():
    broken = SimpleNamespace(host="127.0.0.1", port=8787,
                             bridge_program="gobridge")
    with pytest.raises(TransportConfigError) as exc:
        build_boot_transport(
            {"whatsapp": broken},
            env={**LIVE, "NM_TRANSPORT_ROUTES": "wa-whatsmeow"})
    assert "wa-whatsmeow" in str(exc.value)
    assert "_send_cmd" in str(exc.value)


def test_bridge_ambiguous_reply_is_delivery_unknown():
    outcome = classify_reply(
        {"ok": False, "error": "bridge response timeout",
         "ambiguous": True})
    assert not outcome.ok and outcome.delivery_unknown
    assert not outcome.retryable or outcome.delivery_unknown


# ── runtime boot site ────────────────────────────────────────────────

def _bare_runtime(adapters):
    from nomorals.agents.partner.runtime import PartnerRuntime
    rt = object.__new__(PartnerRuntime)
    rt.gateway = SimpleNamespace(adapters=adapters)
    rt.context = SimpleNamespace(extras={})
    rt.settings = SimpleNamespace(chat=SimpleNamespace())
    rt.dry_run = False
    rt.transport_boot = None
    rt.transport_pool = None
    rt.gap_services = None
    rt._transport_boot_error = ""
    rt._transport_fingerprint = None
    return rt


def test_runtime_boot_fake_default_publishes_extras(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("NM_TRANSPORT"):
            monkeypatch.delenv(key)
    adapters = all_adapters()
    rt = _bare_runtime(adapters)
    boot = rt._bind_transport_boot()
    assert boot.mode == "fake"
    assert rt.context.extras["transport_pool"] is boot.pool
    assert rt.context.extras["gap_services"] is boot.gap_services
    assert rt.transport_health()["mode"] == "fake"
    assert adapters["telegram-bot"].calls == []
    # fingerprint: unchanged adapter set is a no-op rebind
    assert rt._bind_transport_boot() is boot


def test_runtime_boot_live_binds_and_rebind_preserves_health(
        monkeypatch):
    monkeypatch.setenv("NM_TRANSPORT_MODE", "live")
    adapters = all_adapters()
    rt = _bare_runtime(adapters)
    boot = rt._bind_transport_boot()
    assert boot.mode == "live"
    assert set(boot.bound_routes) == {
        "wa-whatsmeow", "tg-bot", "tg-userbot", "discord-bot"}
    rt.transport_probe()
    assert adapters["telegram-bot"].calls == [("getMe", {})]
    # hot-stop discord: rebind drops the route, health evidence kept
    del adapters["discord"]
    boot2 = rt._bind_transport_boot()
    assert boot2 is not boot
    assert "discord-bot" not in boot2.bound_routes
    assert boot2.gap_services.missing_platforms == ("discord",)
    assert boot2.pool.health.snapshot()["tg-bot"]["last_probe"] == "ok"
    assert SENTINEL not in json.dumps(rt.transport_health())


def test_runtime_boot_live_refusal_named_not_silent_fake(monkeypatch):
    monkeypatch.setenv("NM_TRANSPORT_MODE", "live")
    monkeypatch.setenv("NM_TRANSPORT_ROUTES", "tg-bot,discord-bot")
    rt = _bare_runtime({"telegram-bot": FakeBot()})
    assert rt._bind_transport_boot() is None
    health = rt.transport_health()
    assert health["ok"] is False
    assert "discord-bot" in health["error"]
    assert rt.transport_pool is None
    assert "transport_pool" not in rt.context.extras
