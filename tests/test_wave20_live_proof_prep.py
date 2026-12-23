"""Wave 20 builder D: live-proof campaign preparation.

The probe script must be safe to prepare and test: dry-run by default
(sends nothing, reads no credentials), --live as the only traffic gate,
secret-free records compatible with the wave-19 live_proof validator,
count-only Telegram roster, WhatsApp self-chat /help round-trip design,
and GoldenSwing doctor as checklist-only (separate repo, RDP).

No test here makes real traffic: a socket guard fails any test that
tries, and live paths run against injected fake transports with fake
evidence.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
from pathlib import Path

import pytest

from nomorals.capability_ladder.live_proof import (
    validate_live_proof,
    validate_probe_record,
)

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
DOC = REPO / "docs" / "LIVE_PROOF_CAMPAIGN.md"

_spec = importlib.util.spec_from_file_location("probe_live_proof", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof"] = probe
_spec.loader.exec_module(probe)

FAKE_SECRET = "sk-fakefakefakefake1234567890"
FAKE_BOT_TOKEN = "123456789:AAFakeFakeFakeFakeFakeFakeFake12"

ALL_PROBES = ["provider", "deployment", "surface", "telegram-roster",
              "whatsapp-selfchat", "goldenswing-doctor"]


@pytest.fixture(autouse=True)
def socket_guard(monkeypatch):
    """Any real socket use in any test is a hard failure."""
    def _blocked(*args, **kwargs):
        raise AssertionError("socket use attempted in live-proof prep tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


# ---------------------------------------------------------------------------
# Dry-run: plan only, sends nothing, reads no credentials.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ALL_PROBES)
def test_dry_run_plan_sends_nothing_and_reads_no_env(name, capsys):
    # Even with secrets sitting in the env, dry-run must not surface them
    # (it does not read values at all) and must not touch the transport.
    def exploding_transport(*args):
        raise AssertionError("dry-run must not use transport")

    env = {"LIVE_PROOF_PROVIDER_API_KEY": FAKE_SECRET,
           "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN}
    rc = probe.main([name], env=env, transport=exploding_transport)
    out = capsys.readouterr().out
    assert rc == 0
    assert "DRY-RUN" in out and "nothing sent" in out
    assert FAKE_SECRET not in out and FAKE_BOT_TOKEN not in out
    # Plan states where it runs and what it unlocks.
    assert probe.PROBES[name]["where"].split("(")[0].strip()[:20] in out
    assert "unlocks" in out


def test_dry_run_plan_names_required_env_without_values():
    plan = probe.plan_text("telegram-roster")
    for name in probe.PROBES["telegram-roster"]["env_required"]:
        assert name in plan
    assert "count" in plan.lower()
    assert "no member" in plan.lower()


def test_goldenswing_plan_is_checklist_only_for_rdp():
    plan = probe.plan_text("goldenswing-doctor")
    assert "RDP" in plan and "run_mt5.py --doctor" in plan
    assert "checklist only" in plan


# ---------------------------------------------------------------------------
# --live gate.
# ---------------------------------------------------------------------------

def test_live_without_env_fails_closed_naming_vars_only(capsys):
    rc = probe.main(["provider", "--live"], env={},
                    transport=lambda *a: (200, b"{}"))
    captured = capsys.readouterr()
    assert rc == probe.EXIT_LIVE_FAILED
    assert "LIVE_PROOF_PROVIDER_API_KEY" in captured.err
    assert "No record minted" in captured.err


def test_goldenswing_live_is_refused_even_with_flag(capsys):
    rc = probe.main(["goldenswing-doctor", "--live"], env={},
                    transport=lambda *a: (200, b"{}"))
    captured = capsys.readouterr()
    assert rc == probe.EXIT_LIVE_FAILED
    assert "RDP" in captured.err and "No record minted" in captured.err


# ---------------------------------------------------------------------------
# Live paths against fake transports: records validate, secrets never leak.
# ---------------------------------------------------------------------------

def _fake_transport(responses):
    calls = []

    def transport(method, url, headers, body):
        calls.append((method, url, dict(headers), body))
        for match, response in responses:
            if match in url:
                return response
        raise AssertionError(f"unexpected URL in fake transport: {url}")

    transport.calls = calls
    return transport


def test_provider_live_record_validates_and_secret_never_printed(capsys):
    transport = _fake_transport([("/chat/completions", (
        200, json.dumps({"choices": [{"message": {"content": "pong"}}]}
                        ).encode()))])
    env = {"LIVE_PROOF_PROVIDER_API_KEY": FAKE_SECRET,
           "LIVE_PROOF_PROVIDER_MODEL": "fake-model-1"}
    rc = probe.main(["provider", "--live"], env=env, transport=transport)
    out = capsys.readouterr().out
    assert rc == 0 and "VERIFIED" in out
    assert FAKE_SECRET not in out
    # The key travelled only in the Authorization header.
    assert transport.calls[0][2]["Authorization"] == f"Bearer {FAKE_SECRET}"
    record = json.loads(out[out.index("{"):out.rindex("}") + 1])
    assert record["kind"] == "provider" and record["model"] == "fake-model-1"
    assert validate_probe_record("provider", record)["valid"]


def test_provider_http_error_mints_nothing_and_redacts(capsys):
    # Even if an error path echoed the secret, output must be scrubbed.
    def transport(method, url, headers, body):
        raise RuntimeError(f"boom {headers['Authorization']} {FAKE_SECRET}")

    env = {"LIVE_PROOF_PROVIDER_API_KEY": FAKE_SECRET}
    rc = probe.main(["provider", "--live"], env=env, transport=transport)
    captured = capsys.readouterr()
    assert rc == probe.EXIT_LIVE_FAILED
    assert FAKE_SECRET not in captured.out + captured.err
    assert "<redacted>" in captured.err


def test_deployment_requires_reported_version_and_exact_match():
    env = {"LIVE_PROOF_DEPLOYMENT_URL": "https://deploy.example/version",
           "LIVE_PROOF_EXPECTED_VERSION": "abc123"}
    ok = _fake_transport([("/version", (
        200, json.dumps({"version": "abc123"}).encode()))])
    record, verdict = probe.run_live("deployment", env, ok)
    assert validate_probe_record("deployment", record)["valid"]
    assert record["version"] == "abc123" and "abc123" in verdict

    mismatch = _fake_transport([("/version", (
        200, json.dumps({"version": "old999"}).encode()))])
    with pytest.raises(probe.ProbeFailure, match="expected abc123"):
        probe.run_live("deployment", env, mismatch)

    no_version = _fake_transport([("/version", (
        200, json.dumps({"status": "up"}).encode()))])
    with pytest.raises(probe.ProbeFailure, match="refusing to invent"):
        probe.run_live("deployment", env, no_version)


def test_surface_generic_requires_connected_true():
    env = {"LIVE_PROOF_SURFACE_URL": "https://deploy.example/surface",
           "LIVE_PROOF_SURFACE_NAME": "telegram",
           "LIVE_PROOF_SURFACE_ACCOUNT_LABEL": "devon-public-bot"}
    down = _fake_transport([("/surface", (
        200, json.dumps({"surface": "telegram", "connected": False}
                        ).encode()))])
    with pytest.raises(probe.ProbeFailure, match="not reported connected"):
        probe.run_live("surface", env, down)
    up = _fake_transport([("/surface", (
        200, json.dumps({"surface": "telegram", "connected": True}
                        ).encode()))])
    record, _ = probe.run_live("surface", env, up)
    assert validate_probe_record("surface", record)["valid"]


def _telegram_env():
    return {"TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
            "LIVE_PROOF_TELEGRAM_CHAT_ID": "-100123",
            "TELEGRAM_API_ID": "12345",
            "TELEGRAM_API_HASH": "fakehashfakehashfakehashfake12",
            "LIVE_PROOF_TELEGRAM_SESSION": "devon.session"}


def _telegram_transport(standing="administrator", total=250):
    return _fake_transport([
        ("getMe", (200, json.dumps(
            {"ok": True, "result": {"id": 999, "username": "devon_bot"}}
        ).encode())),
        ("getChatMemberCount", (200, json.dumps(
            {"ok": True, "result": total}).encode())),
        ("getChatMember", (200, json.dumps(
            {"ok": True, "result": {"status": standing}}).encode())),
    ])


def test_telegram_roster_count_only_record_validates(capsys):
    transport = _telegram_transport()
    rc_env = _telegram_env()
    record, verdict = probe.run_live(
        "telegram-roster", rc_env, transport,
        roster_counter=lambda env, chat: 240)
    assert validate_probe_record("surface", record)["valid"]
    assert record["surface"] == "telegram"
    assert record["roster_counted"] == 240
    assert record["chat_member_total"] == 250
    assert record["roster_coverage"] == 0.96
    blob = json.dumps(record) + verdict
    assert FAKE_BOT_TOKEN not in blob
    # No member-data-shaped fields anywhere in the record.
    for forbidden in ("username", "first_name", "user_id", "members",
                      "participants"):
        assert forbidden not in record


def test_telegram_roster_non_admin_mints_nothing():
    with pytest.raises(probe.ProbeFailure, match="not administrator"):
        probe.run_live("telegram-roster", _telegram_env(),
                       _telegram_transport(standing="member"),
                       roster_counter=lambda env, chat: 240)


def test_telegram_roster_partial_mtproto_mints_nothing():
    def no_mtproto(env, chat):
        raise probe.ProbeFailure("MTProto route unavailable: telethon "
                                 "not installed -- roster coverage NOT "
                                 "verified, no record minted")
    with pytest.raises(probe.ProbeFailure, match="NOT verified"):
        probe.run_live("telegram-roster", _telegram_env(),
                       _telegram_transport(), roster_counter=no_mtproto)


def test_whatsapp_selfchat_round_trip_design():
    env = {"LIVE_PROOF_WHATSAPP_PROBE_URL":
           "https://deploy.example/probe/whatsapp-selfchat"}
    sent_no_reply = _fake_transport([("whatsapp-selfchat", (
        200, json.dumps({"sent": True, "replied": False}).encode()))])
    with pytest.raises(probe.ProbeFailure, match="wave-18 failure class"):
        probe.run_live("whatsapp-selfchat", env, sent_no_reply)

    ok = _fake_transport([("whatsapp-selfchat", (
        200, json.dumps({"sent": True, "replied": True,
                         "reply_sha256": "0" * 64}).encode()))])
    record, verdict = probe.run_live("whatsapp-selfchat", env, ok)
    assert validate_probe_record("surface", record)["valid"]
    assert record["surface"] == "whatsapp"
    assert record["round_trip_command"] == "/help"
    # Exactly one probe POST carrying the /help self-chat design.
    assert len(ok.calls) == 1
    assert json.loads(ok.calls[0][3]) == {"command": "/help",
                                           "target": "self"}


def test_redact_scrubs_known_values_and_patterns():
    text = (f"key={FAKE_SECRET} bot={FAKE_BOT_TOKEN} "
            "auth=Bearer abcdefghijklmnop plain=hello")
    out = probe.redact(text, [FAKE_SECRET])
    assert FAKE_SECRET not in out and FAKE_BOT_TOKEN not in out
    assert "abcdefghijklmnop" not in out and "hello" in out


def test_full_fake_campaign_reaches_live_capability_ceiling(tmp_path):
    """Three fake-evidence records through the real validator: the
    campaign's record plumbing is sound.  (Fake transport = plumbing
    proof only; real ceiling still needs real probes -- see doc.)"""
    provider, _ = probe.run_live(
        "provider", {"LIVE_PROOF_PROVIDER_API_KEY": FAKE_SECRET},
        _fake_transport([("/chat/completions", (
            200, b'{"choices":[{"message":{"content":"pong"}}]}'))]))
    deployment, _ = probe.run_live(
        "deployment",
        {"LIVE_PROOF_DEPLOYMENT_URL": "https://d.example/version"},
        _fake_transport([("/version", (
            200, b'{"version":"abc123"}'))]))
    whatsapp, _ = probe.run_live(
        "whatsapp-selfchat",
        {"LIVE_PROOF_WHATSAPP_PROBE_URL": "https://d.example/wa"},
        _fake_transport([("/wa", (
            200, b'{"sent":true,"replied":true}'))]))
    records_file = tmp_path / "records.json"
    for record in (provider, deployment, whatsapp):
        probe.merge_record(records_file, record)
    merged = json.loads(records_file.read_text())
    verdict = validate_live_proof(merged)
    assert verdict["claim_ceiling"] == "live_capability"
    assert FAKE_SECRET not in records_file.read_text()


def test_merge_surface_records_accumulate_per_surface(tmp_path):
    path = tmp_path / "records.json"
    tg, _ = probe.run_live("telegram-roster", _telegram_env(),
                           _telegram_transport(),
                           roster_counter=lambda env, chat: 240)
    wa, _ = probe.run_live(
        "whatsapp-selfchat",
        {"LIVE_PROOF_WHATSAPP_PROBE_URL": "https://d.example/wa"},
        _fake_transport([("/wa", (200, b'{"sent":true,"replied":true}'))]))
    probe.merge_record(path, tg)
    probe.merge_record(path, wa)
    merged = json.loads(path.read_text())
    assert {r["surface"] for r in merged["surface"]} == {"telegram",
                                                          "whatsapp"}


# ---------------------------------------------------------------------------
# Campaign doc: ordered, device-honest, consistent with the script.
# ---------------------------------------------------------------------------

def test_campaign_doc_covers_every_probe_with_where_and_remedy():
    text = DOC.read_text(encoding="utf-8")
    for name in ALL_PROBES:
        assert name in text, name
    for phrase in ("phone", "RDP", "deployment", "--live", "dry-run",
                   "live_capability", "records.json"):
        assert phrase.lower() in text.lower(), phrase
    # No secret-shaped material in the doc.
    assert probe.redact(text) == text
