"""Wave 34 builder C: themes/design live-proof prep.

Pins the preparation for the wave-33 debt (preview cards in a real
group, rotation changeover, SVG/buttons on Telegram + WhatsApp):
the checked theme x platform packet and fake-transport tap proof
(``nomorals/designux/live_proof.py``), the deployment endpoint
with honest 503 unconfigured (``nomorals/api/theme_probe_routes.py``),
the env-configured runner with pre-send preflight
(``nomorals/api/theme_probe_runners.py``), and the campaign script
(``scripts/probe_themes_design.py``: dry-run default, ``--fake``
shape proof, ``--live`` re-checking every ack field).

No real traffic: socket-guarded, fake transports only.  Nothing
here proves anything live; the run with Stephanie is still owed
(``docs/WAVE34_THEMES_LIVE_PROOF.md``).
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.server import APIServer, Principal
from nomorals.api.theme_probe_routes import register_theme_probe_routes
from nomorals.api.theme_probe_runners import (
    ThemeProbeUnconfigured,
    build_theme_probe_runner,
    make_fake_theme_runner,
    theme_probe_config,
)
from nomorals.core.policy import Capability, CapabilitySet
from nomorals.designux.identity import THEME_FAMILIES, THEME_NAMES
from nomorals.designux.live_proof import (
    FakeThemeTransport,
    build_theme_probe_packet,
    rotation_probe,
    run_fake_theme_probe,
    theme_button_payload,
)

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "WAVE34_THEMES_LIVE_PROOF.md"
DAY = date(2026, 12, 23)

OWNER_TOKEN = "fake-owner-token-not-real"
THEMES_BEARER = "fake-themes-bearer-not-real"
BASE_ENV = {"NM_PROBE_MIN_INTERVAL_S": "0",
            "LIVE_PROOF_THEMES_BEARER": THEMES_BEARER}
CONFIG_ENV = {
    **BASE_ENV,
    "NM_PROBE_THEMES_TENANT": "lagos-group",
    "NM_PROBE_THEMES_WHATSAPP_CHAT": "whatsapp:111@g.us",
    "NM_PROBE_THEMES_TELEGRAM_CHAT": "telegram-bot:-222",
    "NM_PROBE_THEMES_MEMBER": "member-1",
}

_spec = importlib.util.spec_from_file_location(
    "probe_themes_design_w34", REPO / "scripts" / "probe_themes_design.py")
script = importlib.util.module_from_spec(_spec)
sys.modules["probe_themes_design_w34"] = script
_spec.loader.exec_module(script)


@pytest.fixture(autouse=True)
def socket_guard(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("socket use attempted in wave-34 "
                             "themes live-proof tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


# ── packet: themes x platforms, fonts, cards, buttons ────────────

def test_packet_covers_all_themes_both_platforms_checked():
    packet = build_theme_probe_packet("lagos-group", DAY)
    assert packet["ok"] is True
    assert packet["status"] == "picked-rotate-all-three"
    assert packet["pick"] == "rotate"
    assert packet["cells_total"] == 6 and packet["cells_ok"] == 6
    assert {(c["theme"], c["platform"]) for c in packet["cells"]} == {
        (t, p) for t in THEME_NAMES for p in ("whatsapp", "telegram")}
    for cell in packet["cells"]:
        fam = THEME_FAMILIES[cell["theme"]]
        assert all(cell["checks"].values()), cell["checks"]
        assert cell["motif"] == fam.motif
        assert cell["divider"] == fam.divider
        assert cell["pattern"] == fam.pattern
        assert cell["audit"]["ok"] and cell["audit"]["wcag"] == "AAA"
        assert cell["palette"]["background"].startswith("#")
        for role, font in (("header", fam.header_font),
                           ("body", fam.body_font),
                           ("accent", fam.accent_font)):
            probe = cell["fonts"][role]
            assert probe["font"] == font
            assert probe["styled"] and probe["plain_inverts"]
            assert probe["letter_coverage"] == 1.0
            assert probe["plain_twin"] == "Arena Champion"
        assert cell["preview"]["svg_chars"] > 1000
        assert len(cell["card"]["svg_sha256"]) == 64
        assert cell["preview"]["alt_text"]
        assert "Powered by peacethefirst" in cell["message"]["plain"]


def test_packet_default_variants_and_forced_dark_light():
    packet = build_theme_probe_packet("t", DAY)
    dark = {c["theme"]: c["dark"] for c in packet["cells"]}
    assert dark == {"neon": True, "royal": False, "lagos_pop": False}
    for forced in (True, False):
        forced_packet = build_theme_probe_packet("t", DAY, dark=forced)
        assert forced_packet["ok"]
        assert all(c["dark"] is forced
                   for c in forced_packet["cells"])


def test_packet_unknown_theme_or_platform_is_loud():
    with pytest.raises(ValueError):
        build_theme_probe_packet("t", DAY, themes=["neon", "nope"])
    with pytest.raises(ValueError):
        build_theme_probe_packet("t", DAY, platforms=["sms"])
    with pytest.raises(ValueError):
        build_theme_probe_packet("t", DAY, themes=[])


def test_button_payloads_respect_platform_budgets_and_gaps():
    for theme in THEME_NAMES:
        wa = theme_button_payload(theme, "whatsapp")
        assert wa["kind"] == "quick_reply+list" and wa["ok"]
        assert len(wa["buttons"]) == 3
        assert all(len(b["title"]) <= 20 for b in wa["buttons"])
        assert all(len(r["title"]) <= 24
                   for r in wa["list"]["rows"])
        assert wa["numbered_fallback"].startswith("1. ")
        assert any("no button colours" in g for g in wa["gaps"])
        tg = theme_button_payload(theme, "telegram")
        assert tg["kind"] == "inline_keyboard" and tg["ok"]
        for row in tg["keyboard"]:
            (button,) = row
            assert button["callback_bytes"] <= 64
            assert button["callback_data"].startswith(f"theme:{theme}:")
            assert button["style"] in ("primary", "success", "danger")
        # Same semantic actions on both routes.
        assert {b["id"] for b in wa["buttons"]} == {
            row[0]["callback_data"] for row in tg["keyboard"]}


def test_rotation_probe_covers_all_three_no_block_repeat():
    probe = rotation_probe("lagos-group", DAY)
    assert probe["ok"] and probe["coverage_ok"]
    assert set(probe["families_covered"]) == set(THEME_NAMES)
    assert probe["block_repeats"] == 0
    assert probe["today_theme"] in THEME_NAMES
    assert probe["next_change"] > DAY.isoformat()
    assert len(probe["schedule"]) == 21


# ── fake transport: send dedupe + bound exactly-once taps ────────

def test_fake_transport_tap_binding_exactly_once():
    packet = build_theme_probe_packet(
        "t", DAY, themes=["neon"], platforms=["whatsapp"])
    cell = packet["cells"][0]
    clock = [1000.0]
    transport = FakeThemeTransport(clock=lambda: clock[0], ttl_s=60)
    sent = transport.send(cell, member="stephanie", op_id="op-1")
    assert sent["fake"] is True and sent["live"] is False
    again = transport.send(cell, member="stephanie", op_id="op-1")
    assert again["duplicate"] and again["message_id"] == sent["message_id"]
    assert len(transport.sent) == 1
    token = sent["tokens"]["theme:neon:keep"]
    stranger = transport.tap(token, member="stranger")
    assert stranger["reason"] == "wrong_member"
    assert not stranger["dispatched"]
    # Wrong member did not consume: the rightful tap still works.
    first = transport.tap(token, member="stephanie")
    assert first["dispatched"] and first["action"] == "theme:neon:keep"
    replay = transport.tap(token, member="stephanie")
    assert replay["duplicate"] and not replay["dispatched"]
    assert len(transport.dispatches) == 1
    assert transport.tap("theme:neon:keep:nope",
                         member="stephanie")["reason"] == "unknown_token"
    clock[0] += 61
    expired = transport.tap(sent["tokens"]["theme:neon:next"],
                            member="stephanie")
    assert expired["reason"] == "expired" and not expired["dispatched"]


def test_run_fake_theme_probe_ack_is_honestly_fake():
    ack = run_fake_theme_probe("lagos-group", DAY)
    assert ack["ok"] is True
    assert ack["fake"] is True and ack["live"] is False
    assert ack["cells_total"] == ack["cells_ok"] == 6
    assert ack["sent"] == ack["taps_dispatched"] == 6
    assert ack["duplicate_dispatches"] == 0
    assert ack["duplicate_taps_refused"] == 6
    assert ack["wrong_member_refused"] == 6
    assert ack["resent_deduped"] == 6
    assert ack["fonts_ok"] and ack["cards_ok"] and ack["buttons_ok"]
    assert ack["wcag_ok"] and ack["rotation_ok"]
    assert set(ack["families_covered"]) == set(THEME_NAMES)
    assert len(ack["evidence_sha256"]) == 64
    # Counts/hashes only: no card body rides the ack.
    assert "Arena Champion" not in json.dumps(ack)


# ── runner: env config, preflight 503, live-shaped seams ─────────

def test_runner_unconfigured_builds_nothing_and_names_missing():
    runner, wiring = build_theme_probe_runner(
        SimpleNamespace(), env=dict(BASE_ENV))
    assert runner is None
    assert wiring["configured"] is False
    assert "NM_PROBE_THEMES_TENANT" in wiring["missing_env"]
    assert "NM_PROBE_THEMES_WHATSAPP_CHAT" in wiring["missing_env"]
    assert "NM_PROBE_THEMES_TELEGRAM_CHAT" in wiring["missing_env"]
    assert "NM_PROBE_THEMES_MEMBER" in wiring["missing_env"]
    config = theme_probe_config(CONFIG_ENV)
    assert config.configured and config.missing() == []


def test_runner_configured_without_seams_refuses_before_sending():
    runner, wiring = build_theme_probe_runner(
        SimpleNamespace(), env=dict(CONFIG_ENV))
    assert runner is not None and wiring["configured"] is True
    # Wiring is destination-free.
    assert "111@g.us" not in json.dumps(wiring)
    assert "-222" not in json.dumps(wiring)
    with pytest.raises(ThemeProbeUnconfigured) as exc:
        runner({"themes": THEME_NAMES,
                "platforms": ("whatsapp", "telegram"),
                "dark": None}, 90)
    assert any("themes_probe_sender" in m for m in exc.value.missing)
    assert any("tap_waiter" in m for m in exc.value.missing)


def _live_context(render="native", tap=True):
    calls = {"send": [], "tap": []}

    def sender(cell, destination, member, timeout_s):
        calls["send"].append((cell["theme"], cell["platform"],
                              destination, member))
        route = "baileys" if cell["platform"] == "whatsapp" \
            else "telegram-bot"
        return {"sent": True, "render": render, "route": route}

    def waiter(action, member, timeout_s):
        calls["tap"].append((action, member))
        return {"tap_received": tap, "dispatched_once": tap,
                "duplicate_dispatches": 0}

    context = SimpleNamespace(themes_probe_sender=sender,
                              themes_probe_tap_waiter=waiter)
    return context, calls


def test_runner_live_shaped_sends_and_taps_every_cell():
    context, calls = _live_context()
    runner, _ = build_theme_probe_runner(context, env=dict(CONFIG_ENV))
    ack = runner({"themes": THEME_NAMES,
                  "platforms": ("whatsapp", "telegram"),
                  "dark": None}, 90)
    assert ack["ok"] is True and ack["live"] is True
    assert ack["fake"] is False
    assert ack["sent"] == ack["taps_dispatched"] == 6
    assert ack["renders"] == {"whatsapp": "native",
                              "telegram": "native"}
    assert ack["routes"] == {"whatsapp": "baileys",
                             "telegram": "telegram-bot"}
    assert len(calls["send"]) == 6 and len(calls["tap"]) == 6
    # Destinations came from env, member bound on every tap.
    assert {c[2] for c in calls["send"]} == {
        "whatsapp:111@g.us", "telegram-bot:-222"}
    assert {c[1] for c in calls["tap"]} == {"member-1"}
    assert "111@g.us" not in json.dumps(ack)


def test_runner_numbered_render_and_missing_tap_fail_honestly():
    context, _ = _live_context(render="numbered")
    runner, _ = build_theme_probe_runner(context, env=dict(CONFIG_ENV))
    ack = runner({"themes": THEME_NAMES,
                  "platforms": ("whatsapp", "telegram"),
                  "dark": None}, 90)
    assert ack["ok"] is False and ack["renders"]["whatsapp"] == "numbered"

    context, _ = _live_context(tap=False)
    runner, _ = build_theme_probe_runner(context, env=dict(CONFIG_ENV))
    ack = runner({"themes": THEME_NAMES,
                  "platforms": ("whatsapp", "telegram"),
                  "dark": None}, 90)
    assert ack["ok"] is False and ack["taps_dispatched"] == 0


def test_runner_missing_platform_destination_preflights():
    context, calls = _live_context()
    env = {k: v for k, v in CONFIG_ENV.items()
           if k != "NM_PROBE_THEMES_TELEGRAM_CHAT"}
    runner, _ = build_theme_probe_runner(context, env=env)
    assert runner is not None  # WhatsApp configured: runner exists
    with pytest.raises(ThemeProbeUnconfigured) as exc:
        runner({"themes": THEME_NAMES,
                "platforms": ("whatsapp", "telegram"),
                "dark": None}, 90)
    assert exc.value.missing == ["NM_PROBE_THEMES_TELEGRAM_CHAT"]
    assert calls["send"] == []  # nothing sent before the refusal
    # WhatsApp-only request runs fine on the same config.
    ack = runner({"themes": THEME_NAMES,
                  "platforms": ("whatsapp",), "dark": None}, 90)
    assert ack["ok"] is True and ack["cells_total"] == 3


# ── endpoint: 503 unconfigured, auth, dedupe, honest acks ────────

def make_server(*, runner=None, env=None, context=None,
                principals=None):
    context = context or SimpleNamespace(settings=None, db=None)
    server = APIServer(context, token=OWNER_TOKEN,
                       principals=principals)
    register_theme_probe_routes(
        server, context, runner=runner,
        env=dict(BASE_ENV if env is None else env))
    return server


def dispatch(server, body, bearer=THEMES_BEARER, principal=None):
    if principal is None:
        principal = server.resolve_principal(f"Bearer {bearer}")
        assert principal is not None
    return server.dispatch("POST", "/probe/themes-design", body, {},
                           principal=principal)


def body(**extra):
    return {"probe": "themes-design", **extra}


def live_runner(**overrides):
    context, _calls = _live_context()
    runner, _ = build_theme_probe_runner(context, env=dict(CONFIG_ENV))
    if not overrides:
        return runner

    def wrapped(request, timeout_s):
        return {**runner(request, timeout_s), **overrides}

    return wrapped


def test_endpoint_unconfigured_is_honest_503_naming_missing():
    server = make_server()
    status, ack = dispatch(server, body())
    assert status == 503
    assert ack["ok"] is False
    assert ack["error_code"] == "runner_not_wired"
    assert "NM_PROBE_THEMES_TENANT" in ack["missing"]
    assert "NM_PROBE_THEMES_MEMBER" in ack["missing"]
    assert server.theme_probe_wiring["configured"] is False
    assert server.theme_probe_wiring["bearer_env_configured"] is True


def test_endpoint_live_runner_passes_and_dedupes():
    calls = []
    inner = live_runner()

    def counting(request, timeout_s):
        calls.append(request)
        return inner(request, timeout_s)

    server = make_server(runner=counting)
    status, ack = dispatch(server, body(idempotency_key="run-1"))
    assert status == 200 and ack["ok"] is True
    assert ack["live"] is True and ack["fake"] is False
    assert ack["cells_total"] == ack["cells_ok"] == 6
    assert ack["taps_dispatched"] == 6
    assert ack["renders"] == {"telegram": "native",
                              "whatsapp": "native"}
    assert ack["deduped"] is False
    status, replay = dispatch(server, body(idempotency_key="run-1"))
    assert status == 200 and replay["deduped"] is True
    assert replay["ok"] is True
    assert len(calls) == 1  # retry replays, never re-sends cards


def test_endpoint_fake_runner_ack_cannot_pass_as_live():
    server = make_server(runner=make_fake_theme_runner("t", DAY))
    status, ack = dispatch(server, body())
    assert status == 200
    assert ack["fake"] is True and ack["live"] is False
    assert ack["ok"] is False
    assert ack["error_code"] == "fake_transport_not_live"
    assert ack["cells_ok"] == 6  # shape relayed faithfully
    assert ack["renders"] == {"telegram": "fake", "whatsapp": "fake"}


def test_endpoint_numbered_render_and_unknown_route_fail():
    server = make_server(runner=live_runner(
        renders={"whatsapp": "numbered", "telegram": "native"}))
    status, ack = dispatch(server, body())
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == "render_not_native"

    server = make_server(runner=live_runner(
        routes={"whatsapp": "carrier-pigeon",
                "telegram": "telegram-bot"}))
    status, ack = dispatch(server, body())
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == "route_unknown"
    assert ack["routes"]["whatsapp"] == ""  # unnamed route dropped


def test_endpoint_auth_and_request_validation():
    server = make_server(runner=live_runner())
    # Owner bearer works; dedicated bearer works (used above).
    status, ack = dispatch(server, body(), bearer=OWNER_TOKEN)
    assert status == 200 and ack["ok"] is True
    # A general social principal is refused by name.
    social = Principal(
        name="social-helper",
        grant=CapabilitySet.of(Capability.SOCIAL_DM,
                               Capability.SOCIAL_POST))
    status, ack = dispatch(server, body(), principal=social)
    assert status == 403
    assert ack["error_code"] == "probe_principal_required"
    # Another probe's bearer is refused too.
    other = Principal(
        name="probe-buttons",
        grant=CapabilitySet.of(Capability.SOCIAL_DM,
                               Capability.SOCIAL_POST))
    status, _ack = dispatch(server, body(), principal=other)
    assert status == 403
    for bad in ({"probe": "whatsapp-buttons"},
                body(chat="whatsapp:999@g.us"),      # no destinations
                body(themes=["neon", "nope"]),
                body(platforms=["sms"]),
                body(themes=["neon", "neon"]),
                body(dark="yes"),
                body(idempotency_key="bad key!"),
                body(timeout_s="soon")):
        status, ack = dispatch(server, bad)
        assert status == 400, bad
        assert ack["error_code"] == "invalid_probe_request"


def test_endpoint_unconfigured_runner_503_not_cached():
    attempts = []

    def flaky(request, timeout_s):
        attempts.append(1)
        if len(attempts) == 1:
            raise ThemeProbeUnconfigured(
                ["themes_probe_sender (live sender seam)"])
        return live_runner()(request, timeout_s)

    server = make_server(runner=flaky)
    status, ack = dispatch(server, body(idempotency_key="run-2"))
    assert status == 503
    assert ack["error_code"] == "probe_unconfigured"
    assert ack["missing"] == ["themes_probe_sender (live sender seam)"]
    # Same key retries for real once configured.
    status, ack = dispatch(server, body(idempotency_key="run-2"))
    assert status == 200 and ack["ok"] is True


def test_endpoint_runner_error_and_malformed_ack_are_502():
    def boom(request, timeout_s):
        raise RuntimeError("secret-shaped detail must not leak")

    server = make_server(runner=boom)
    status, ack = dispatch(server, body())
    assert status == 502 and ack["error_code"] == "runner_error"
    assert "RuntimeError" in ack["error"]
    assert "secret-shaped" not in json.dumps(ack)
    assert ack["delivery_unknown"] is True

    server = make_server(runner=lambda req, t: {"ok": True})
    status, ack = dispatch(server, body())
    assert status == 502
    assert ack["error_code"] == "malformed_runner_ack"

    # Extra runner fields (chat ids, card bodies) are dropped.
    server = make_server(runner=live_runner(
        chat_id="whatsapp:111@g.us", card_body="Arena Champion"))
    status, ack = dispatch(server, body())
    assert status == 200 and ack["ok"] is True
    assert "111@g.us" not in json.dumps(ack)
    assert "Arena Champion" not in json.dumps(ack)


def test_endpoint_min_interval_and_subset_request():
    server = make_server(runner=live_runner(),
                         env={**BASE_ENV,
                              "NM_PROBE_MIN_INTERVAL_S": "60"})
    status, ack = dispatch(server, body(themes=["lagos_pop"],
                                        platforms=["whatsapp"]))
    assert status == 200 and ack["ok"] is True
    assert ack["cells_total"] == 1
    assert ack["themes_rendered"] == ["lagos_pop"]
    status, ack = dispatch(server, body())
    assert status == 429 and ack["error_code"] == "probe_too_soon"
    assert ack["retry_after_s"] > 0


# ── script: dry-run / fake / live ────────────────────────────────

def test_script_dry_run_plan_and_fake_shape(capsys):
    assert script.main([]) == 0
    plan = capsys.readouterr().out
    assert "DRY-RUN" in plan and "nothing sent" in plan
    assert "LIVE_PROOF_THEMES_PROBE_URL" in plan
    assert "503" in plan
    assert script.main(["--fake", "--tenant", "lagos-group"]) == 0
    fake = capsys.readouterr().out
    assert "SHAPE OK" in fake and "live proof still owed" in fake
    for display in ("Neon Empire", "Royal Ledger", "Lagos Pop"):
        assert display in fake
    assert script.main(["--fake", "--json"]) == 0
    ack = json.loads(capsys.readouterr().out)
    assert ack["fake"] is True and ack["live"] is False and ack["ok"]


def _script_transport(server):
    def transport(method, url, headers, payload):
        principal = server.resolve_principal(
            headers.get("Authorization", ""))
        assert principal is not None
        status, ack = server.dispatch(
            method, "/probe/themes-design",
            json.loads(payload.decode()), {}, principal=principal)
        return status, json.dumps(ack).encode()

    return transport


def test_script_live_end_to_end_mints_surface_records(tmp_path):
    server = make_server(runner=live_runner())
    env = {"LIVE_PROOF_THEMES_PROBE_URL":
           "https://deployment.invalid/probe/themes-design",
           "LIVE_PROOF_THEMES_BEARER": THEMES_BEARER}
    records, verdict = script.run_live(
        env, _script_transport(server))
    assert len(records) == 2
    assert {r["surface"] for r in records} == {"whatsapp", "telegram"}
    assert all(r["probe"] == "themes-design" for r in records)
    assert "VERIFIED" not in verdict  # verdict line, prefix is main's
    assert "6/6 cells" in verdict
    out = tmp_path / "records.json"
    script.merge_records(out, records)
    data = json.loads(out.read_text())
    assert len(data["surface"]) == 2


def test_script_live_refuses_503_fake_and_numbered():
    env = {"LIVE_PROOF_THEMES_PROBE_URL":
           "https://deployment.invalid/probe/themes-design",
           "LIVE_PROOF_THEMES_BEARER": THEMES_BEARER}
    # Unconfigured deployment: honest 503, nothing minted.
    server = make_server()
    with pytest.raises(script.ProbeFailure, match="503"):
        script.run_live(env, _script_transport(server))
    # Fake runner behind the endpoint: shape proof, refused live.
    server = make_server(runner=make_fake_theme_runner("t", DAY))
    with pytest.raises(script.ProbeFailure, match="not live"):
        script.run_live(env, _script_transport(server))
    # Numbered fallback: refused.
    server = make_server(runner=live_runner(
        renders={"whatsapp": "numbered", "telegram": "native"}))
    with pytest.raises(script.ProbeFailure, match="ok=false"):
        script.run_live(env, _script_transport(server))
    # Missing env names only, never values.
    with pytest.raises(script.ProbeFailure, match="names only"):
        script.run_live({}, _script_transport(server))


def test_docs_checklist_pins():
    text = DOC.read_text(encoding="utf-8")
    for needle in ("Neon Empire", "Royal Ledger", "Lagos Pop",
                   "probe_themes_design.py --fake",
                   "probe_themes_design.py --live",
                   "/probe/themes-design",
                   "NM_PROBE_THEMES_TENANT",
                   "LIVE_PROOF_THEMES_BEARER",
                   "503", "fake", "Still owed"):
        assert needle in text, needle
