"""Wave 43 live-proof prep: arena-almanac + platform-implemented-4
probes, dry-run, strict acks, fake transport only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
_spec = importlib.util.spec_from_file_location(
    "probe_live_proof_w43", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w43"] = probe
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
    for name in ("arena-almanac", "platform-implemented-4"):
        assert probe.main([name], env={}) == 0
        out = capsys.readouterr().out
        assert "DRY-RUN" in out and "nothing sent" in out
        assert name in probe.PROBES
        assert name in probe._LIVE_RUNNERS


def test_arena_almanac_strict_acks():
    env = {"LIVE_PROOF_ARENA_PROBE_URL": "https://x/probe"}
    good = _transport({
        "almanac": {"recorded_days": 3, "longest_streak": 2,
                    "gap_count": 1, "almanac_rendered": True},
        "query": {"search_hits": 2, "anniversaries": 4,
                  "diff_identical": True,
                  "diff_changed_fields": 3}})
    record, note = probe.run_live("arena-almanac", env,
                                  transport=good)
    assert record["probe"] == "arena-almanac"
    assert "almanac" in note
    bad = _transport({
        "almanac": {"recorded_days": 3, "longest_streak": 2,
                    "gap_count": 1, "almanac_rendered": True},
        "query": {"search_hits": 0, "anniversaries": 0,
                  "diff_identical": True,
                  "diff_changed_fields": 3}})
    with pytest.raises(probe.ProbeFailure):
        probe.run_live("arena-almanac", env, transport=bad)
    empty = _transport({
        "almanac": {"recorded_days": 0, "longest_streak": 0,
                    "gap_count": 0, "almanac_rendered": True},
        "query": {}})
    with pytest.raises(probe.ProbeFailure):
        probe.run_live("arena-almanac", env, transport=empty)


def test_platform_implemented_4_strict_acks():
    env = {"LIVE_PROOF_PLATFORM_PROBE_URL": "https://x/probe"}
    legs = {
        "whatsapp": ("list_messages", "buttons",
                     "business_quick_replies",
                     "business_away_greeting",
                     "catalog_cart_orders", "flows",
                     "broadcast_lists", "live_location",
                     "group_events", "block_report"),
        "telegram": ("collectible_gifts", "view_once_ttl",
                     "voice_transcription", "giveaways",
                     "affiliate", "ai_editor"),
    }
    good = _transport({phase: {leg: True for leg in names}
                       for phase, names in legs.items()})
    record, note = probe.run_live("platform-implemented-4", env,
                                  transport=good)
    assert record["probe"] == "platform-implemented-4"
    acks = {phase: {leg: True for leg in names}
            for phase, names in legs.items()}
    acks["whatsapp"]["flows"] = False
    with pytest.raises(probe.ProbeFailure, match="flows"):
        probe.run_live("platform-implemented-4", env,
                       transport=_transport(acks))
