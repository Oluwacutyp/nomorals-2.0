"""Wave 42 live-proof prep: arena-history + platform-implemented-3
probes, dry-run, strict acks, fake transport only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
_spec = importlib.util.spec_from_file_location(
    "probe_live_proof_w42", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w42"] = probe
_spec.loader.exec_module(probe)


def _transport(acks):
    calls = []

    def transport(method, url, headers, body):
        payload = json.loads(body.decode())
        calls.append(payload)
        return 200, json.dumps(acks[payload["phase"]]).encode()

    transport.calls = calls
    return transport


def test_dry_run_plans_send_nothing(capsys):
    for name in ("arena-history", "platform-implemented-3"):
        assert probe.main([name], env={}) == 0
        out = capsys.readouterr().out
        assert "DRY-RUN" in out and "nothing sent" in out
        assert name in probe.PROBES
        assert name in probe._LIVE_RUNNERS


def test_arena_history_strict_acks():
    env = {"LIVE_PROOF_ARENA_PROBE_URL": "https://x/probe"}
    good = _transport({
        "history": {"total": 4, "drift_count": 0,
                    "history_rendered": True},
        "bundle": {"bundle_records": 4, "bundle_hash": "abc",
                   "import_replayed": 4,
                   "tamper_refused": True}})
    record, note = probe.run_live("arena-history", env,
                                  transport=good)
    assert record["probe"] == "arena-history"
    assert "tamper" in note
    bad = _transport({
        "history": {"total": 4, "drift_count": 0,
                    "history_rendered": True},
        "bundle": {"bundle_records": 4, "bundle_hash": "abc",
                   "import_replayed": 4,
                   "tamper_refused": False}})
    with pytest.raises(probe.ProbeFailure):
        probe.run_live("arena-history", env, transport=bad)
    empty = _transport({
        "history": {"total": 0, "drift_count": 0,
                    "history_rendered": True},
        "bundle": {}})
    with pytest.raises(probe.ProbeFailure):
        probe.run_live("arena-history", env, transport=empty)


def test_platform_implemented_3_strict_acks():
    env = {"LIVE_PROOF_PLATFORM_PROBE_URL": "https://x/probe"}
    legs = {
        "discord": ("super_reactions", "soundboard",
                    "activities", "voice_stage",
                    "avatar_deco_read", "voice_transcription"),
        "telegram": ("suggested_posts", "premium_gift",
                     "profile", "login_widget", "proxy_link",
                     "translation"),
        "whatsapp": ("poll_multiselect", "voice_speed",
                     "hd_media", "sticker_reactions"),
    }
    good = _transport({phase: {leg: True for leg in names}
                       for phase, names in legs.items()})
    record, note = probe.run_live("platform-implemented-3", env,
                                  transport=good)
    assert record["probe"] == "platform-implemented-3"
    acks = {phase: {leg: True for leg in names}
            for phase, names in legs.items()}
    acks["whatsapp"]["hd_media"] = False
    with pytest.raises(probe.ProbeFailure, match="hd_media"):
        probe.run_live("platform-implemented-3", env,
                       transport=_transport(acks))
