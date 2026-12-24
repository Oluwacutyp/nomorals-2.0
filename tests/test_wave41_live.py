"""Wave 41 live-proof prep: arena-snapshot + platform-implemented-2
probes, dry-run, strict acks, fake transport only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
_spec = importlib.util.spec_from_file_location("probe_live_proof_w41", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w41"] = probe
_spec.loader.exec_module(probe)


def _transport(acks):
    calls = []
    def transport(method, url, headers, body):
        payload = json.loads(body.decode())
        calls.append(payload)
        ack = acks[payload["phase"]]
        if isinstance(ack, list):
            ack = ack.pop(0)
        return 200, json.dumps(ack).encode()
    transport.calls = calls
    return transport


def test_dry_run_plans_send_nothing(capsys):
    for name in ("arena-snapshot", "platform-implemented-2"):
        assert probe.main([name], env={}) == 0
        out = capsys.readouterr().out
        assert "DRY-RUN" in out and "nothing sent" in out
        assert name in probe.PROBES and name in probe._LIVE_RUNNERS


def _snap(status):
    return {f"{k}_status": status for k in
            ("festival", "chronicle", "living_day", "poster")} | \
           {f"{k}_hash": f"hash-{k}" for k in
            ("festival", "chronicle", "living_day", "poster")}


def test_arena_snapshot_strict_acks():
    env = {"LIVE_PROOF_ARENA_PROBE_URL": "https://x/probe"}
    good = _transport({
        "snapshot": [_snap("recorded"), _snap("replayed")],
        "audit": {"audit_ok": True, "verified": 4,
                  "drifted": 0, "tampered": 0}})
    record, verdict = probe.run_live("arena-snapshot", env, transport=good)
    assert record["probe"] == "arena-snapshot"
    assert "replayed" in verdict
    # rewritten hash on replay fails by name
    bad_snap = _snap("replayed"); bad_snap["chronicle_hash"] = "other"
    bad = _transport({"snapshot": [_snap("recorded"), bad_snap],
                      "audit": {"audit_ok": True, "verified": 4,
                                "drifted": 0, "tampered": 0}})
    with pytest.raises(probe.ProbeFailure, match="chronicle.*rewritten|hash changed"):
        probe.run_live("arena-snapshot", env, transport=bad)
    # unbound is not persistence
    unbound = _snap("unbound")
    bad2 = _transport({"snapshot": [unbound]})
    with pytest.raises(probe.ProbeFailure, match="festival"):
        probe.run_live("arena-snapshot", env, transport=bad2)
    # dirty audit fails
    bad3 = _transport({
        "snapshot": [_snap("recorded"), _snap("replayed")],
        "audit": {"audit_ok": False, "verified": 3,
                  "drifted": 1, "tampered": 0}})
    with pytest.raises(probe.ProbeFailure, match="audit"):
        probe.run_live("arena-snapshot", env, transport=bad3)


def test_platform_implemented_2_strict_acks():
    env = {"LIVE_PROOF_PLATFORM_PROBE_URL": "https://x/probe"}
    discord = {leg: True for leg in (
        "stickers_emoji", "onboarding_welcome", "discovery",
        "boosts_read", "history_search", "markdown_spoiler_silent",
        "forward", "presence", "member_welcome")}
    telegram = {leg: True for leg in (
        "checklist", "gift", "boosts_read", "business_connection",
        "paid_media", "game", "message_effect", "protected_content",
        "link_preview", "deep_link")}
    good = _transport({"discord": discord, "telegram": telegram})
    record, _ = probe.run_live("platform-implemented-2", env, transport=good)
    assert record["probe"] == "platform-implemented-2"
    bad = _transport({"discord": {**discord, "forward": False},
                      "telegram": telegram})
    with pytest.raises(probe.ProbeFailure, match="forward"):
        probe.run_live("platform-implemented-2", env, transport=bad)
    bad2 = _transport({"discord": discord,
                       "telegram": {**telegram, "gift": False}})
    with pytest.raises(probe.ProbeFailure, match="gift"):
        probe.run_live("platform-implemented-2", env, transport=bad2)
