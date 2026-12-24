"""Wave 40 live-proof prep: arena-claim-payout +
platform-implemented probes, dry-run, strict acks, fake only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
_spec = importlib.util.spec_from_file_location(
    "probe_live_proof_w40", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w40"] = probe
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
    for name in ("arena-claim-payout", "platform-implemented"):
        assert probe.main([name], env={}) == 0
        out = capsys.readouterr().out
        assert "DRY-RUN" in out and "nothing sent" in out
        assert name in probe.PROBES
        assert name in probe._LIVE_RUNNERS


def test_arena_claim_payout_strict_acks():
    env = {"LIVE_PROOF_ARENA_PROBE_URL": "https://x/probe"}
    good = _transport({
        "balance_before": {"balance_before": 10},
        "claim": [
            {"claimed": True, "replayed": False,
             "payout_status": "paid", "coins": 53,
             "balance_after": 63},
            {"claimed": True, "replayed": True,
             "payout_status": "paid", "coins": 53,
             "balance_after": 63}]})
    record, verdict = probe.run_live("arena-claim-payout", env,
                                     transport=good)
    assert record["probe"] == "arena-claim-payout"
    assert "exactly once" in verdict
    # double-pay delta must fail
    bad = _transport({
        "balance_before": {"balance_before": 10},
        "claim": [
            {"claimed": True, "replayed": False,
             "payout_status": "paid", "coins": 53,
             "balance_after": 63},
            {"claimed": True, "replayed": True,
             "payout_status": "paid", "coins": 53,
             "balance_after": 116}]})
    with pytest.raises(probe.ProbeFailure, match="double-pay"):
        probe.run_live("arena-claim-payout", env, transport=bad)
    # pending is not proof
    pending = _transport({
        "balance_before": {"balance_before": 10},
        "claim": [{"claimed": True, "replayed": False,
                   "payout_status": "pending", "coins": 53,
                   "balance_after": 10}]})
    with pytest.raises(probe.ProbeFailure, match="did not pay"):
        probe.run_live("arena-claim-payout", env,
                       transport=pending)


def test_platform_implemented_strict_acks():
    env = {"LIVE_PROOF_PLATFORM_PROBE_URL": "https://x/probe"}
    discord = {leg: True for leg in (
        "slash_synced", "component_round_trip", "pin_unpin",
        "webhook_lifecycle", "automod_lifecycle", "audit_read",
        "role_lifecycle", "event_lifecycle", "forum_post")}
    good = _transport({
        "discord": discord,
        "telegram_payments": {"stars_invoice": True,
                              "fiat_link": True,
                              "shipping_answered": True}})
    record, verdict = probe.run_live("platform-implemented", env,
                                     transport=good)
    assert record["probe"] == "platform-implemented"
    bad = _transport({
        "discord": {**discord, "forum_post": False},
        "telegram_payments": {"stars_invoice": True,
                              "fiat_link": True,
                              "shipping_answered": True}})
    with pytest.raises(probe.ProbeFailure, match="forum_post"):
        probe.run_live("platform-implemented", env, transport=bad)
