"""Wave 39 live-proof prep: arena-living-day + whatsapp-poll-hd
probes, dry-run by default, strict acks, fake transport only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
_spec = importlib.util.spec_from_file_location(
    "probe_live_proof_w39", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w39"] = probe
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
    for name in ("arena-living-day", "whatsapp-poll-hd"):
        assert probe.main([name], env={}) == 0
        out = capsys.readouterr().out
        assert "DRY-RUN" in out and "nothing sent" in out
        assert name in probe.PROBES
        assert name in probe._LIVE_RUNNERS


def test_arena_living_day_strict_acks():
    env = {"LIVE_PROOF_ARENA_PROBE_URL": "https://x/probe"}
    good = _transport({
        "today": {"rendered": True, "design_ok": True,
                  "claim_coins": 53},
        "claim": [{"claimed": True, "replayed": False,
                   "coins": 53},
                  {"claimed": True, "replayed": True,
                   "coins": 53}],
        "journey_poster": {"journey_shortest": True,
                           "poster_contrast_ok": True}})
    record, verdict = probe.run_live("arena-living-day", env,
                                     transport=good)
    assert record["probe"] == "arena-living-day"
    assert "exactly once" in verdict
    # second claim paying again must fail, minting nothing
    bad = _transport({
        "today": {"rendered": True, "design_ok": True,
                  "claim_coins": 53},
        "claim": [{"claimed": True, "replayed": False,
                   "coins": 53},
                  {"claimed": True, "replayed": False,
                   "coins": 53}],
        "journey_poster": {"journey_shortest": True,
                           "poster_contrast_ok": True}})
    with pytest.raises(probe.ProbeFailure, match="replay"):
        probe.run_live("arena-living-day", env, transport=bad)


def test_whatsapp_poll_hd_strict_acks():
    env = {"LIVE_PROOF_WA_POLL_HD_PROBE_URL": "https://x/probe"}
    good = _transport({
        "poll": {"poll_sent": True, "selectable_count": 2,
                 "vote_tallied": True, "selected_count": 2},
        "hd": {"bridge_accepted": True,
               "recipient_long_edge": 3000},
        "sticker_reaction": {"shape_accepted": True}})
    record, verdict = probe.run_live("whatsapp-poll-hd", env,
                                     transport=good)
    assert record["surface"] == "whatsapp"
    assert "3000px" in verdict
    # downscaled media is not HD
    bad = _transport({
        "poll": {"poll_sent": True, "selectable_count": 2,
                 "vote_tallied": True, "selected_count": 2},
        "hd": {"bridge_accepted": True,
               "recipient_long_edge": 1024},
        "sticker_reaction": {"shape_accepted": True}})
    with pytest.raises(probe.ProbeFailure, match="not HD"):
        probe.run_live("whatsapp-poll-hd", env, transport=bad)
    # sticker shape refusal stays partial, fails loudly
    refused = _transport({
        "poll": {"poll_sent": True, "selectable_count": 2,
                 "vote_tallied": True, "selected_count": 2},
        "hd": {"bridge_accepted": True,
               "recipient_long_edge": 3000},
        "sticker_reaction": {"shape_accepted": False}})
    with pytest.raises(probe.ProbeFailure, match="stays partial"):
        probe.run_live("whatsapp-poll-hd", env,
                       transport=refused)
