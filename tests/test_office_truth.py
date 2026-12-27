import pytest

from nomorals.agents.office_truth import (
    OfficeTruthError, desk_state, floor_layout, inspect_desk)

NOW = 10_000.0
CLAIM = {"title": "3D office truth layer", "head_sha": "1669d032",
         "claimed_at_s": NOW - 60, "board_log": 651}
RECEIPT = {"kind": "claim", "at_s": NOW - 30, "performer": "striker",
           "head_sha": "1669d032"}


def desk(**kw):
    base = {"agent_id": "striker", "label": "striker",
            "claim": dict(CLAIM), "receipt": dict(RECEIPT)}
    base.update(kw)
    return base


def test_proven_working_is_the_only_animated_state():
    s = desk_state(desk(asserted_status="busy"), now_s=NOW)
    assert s["state"] == "working" and s["animated"] is True
    assert s["findings"] == [] and s["receipt_age_s"] == 30


def test_asserted_busy_without_receipt_is_fake_never_animated():
    s = desk_state(desk(asserted_status="busy", receipt=None), now_s=NOW)
    assert s["state"] == "fake_activity" and s["animated"] is False
    assert "asserted_busy_without_proof" in s["findings"]


def test_stale_receipt_asserted_busy_is_fake_and_named_stale():
    old = dict(RECEIPT, at_s=NOW - 901)
    s = desk_state(desk(asserted_status="busy", receipt=old), now_s=NOW)
    assert s["state"] == "fake_activity" and "stale_receipt" in s["findings"]


def test_claim_with_stale_receipt_unasserted_is_stale():
    s = desk_state(desk(receipt=dict(RECEIPT, at_s=NOW - 5000)), now_s=NOW)
    assert s["state"] == "stale" and s["animated"] is False


def test_no_evidence_is_unknown_never_present():
    s = desk_state({"agent_id": "ghost"}, now_s=NOW)
    assert s["state"] == "unknown" and s["animated"] is False
    assert s["findings"] == ["no_evidence"]


def test_fresh_heartbeat_no_claim_is_idle_not_busy():
    s = desk_state(desk(claim=None,
                        receipt={"kind": "heartbeat", "at_s": NOW - 5,
                                 "performer": "striker"}), now_s=NOW)
    assert s["state"] == "idle" and s["animated"] is False


def test_performer_mismatch_and_relay_never_becomes_performer():
    r = dict(RECEIPT, performer="merlin", relayed_by="striker")
    s = desk_state(desk(receipt=r), now_s=NOW)
    assert s["state"] == "performer_mismatch" and s["animated"] is False
    ok = desk_state(desk(receipt=dict(RECEIPT, relayed_by="merlin")),
                    now_s=NOW)
    assert ok["state"] == "working"
    assert ok["receipt"]["performer"] == "striker"
    assert ok["receipt"]["relayed_by"] == "merlin"


def test_head_mismatch_and_future_receipt_named():
    s = desk_state(desk(receipt=dict(RECEIPT, head_sha="deadbeef")),
                   now_s=NOW)
    assert s["state"] == "head_mismatch"
    s = desk_state(desk(receipt=dict(RECEIPT, at_s=NOW + 60)), now_s=NOW)
    assert s["state"] == "future_receipt" and s["animated"] is False


def test_floor_layout_glass_rooms_counts_and_inspect():
    floor = floor_layout([
        desk(asserted_status="busy"),
        {"agent_id": "vrede", "asserted_status": "busy"},
        {"agent_id": "anu", "receipt": {"kind": "heartbeat",
                                        "at_s": NOW - 5,
                                        "performer": "anu"}},
        {"agent_id": "merlin"},
    ], now_s=NOW)
    assert floor["verdict"] == "floor_ready"
    assert [r["room"] for r in floor["rooms"]] == [
        "glass-1", "glass-2", "glass-3", "glass-4"]
    assert floor["rooms"][2]["position"] == {"x": 0, "y": 1, "z": 0}
    assert floor["animated_desks"] == ["striker"]
    assert floor["counts"]["working"] == 1
    assert floor["counts"]["fake_activity"] == 1
    assert floor["counts"]["idle"] == 1
    assert floor["counts"]["unknown"] == 1
    view = inspect_desk(floor, "striker")
    assert view["claim_head"] == "1669d032" and view["board_log"] == 651
    assert view["last_verified_action"] == "claim"
    assert view["verified_performer"] == "striker"
    missing = inspect_desk(floor, "nobody")
    assert missing["state"] == "unknown"
    assert missing["findings"] == ["no_such_desk"]


def test_garbage_and_secret_refused_without_echo():
    for bad in ({"agent_id": ""}, {"agent_id": "x", "bogus": 1},
                desk(claim=dict(CLAIM, head_sha="not-hex!")),
                desk(receipt=dict(RECEIPT, kind="vibes")),
                desk(claim=dict(CLAIM, title="api_key=hunter2secret"))):
        with pytest.raises(OfficeTruthError) as exc:
            desk_state(bad, now_s=NOW)
        assert exc.value.code == "bad_input"
        assert "hunter2secret" not in str(exc.value)
    with pytest.raises(OfficeTruthError):
        floor_layout([], now_s=NOW)
    with pytest.raises(OfficeTruthError):
        floor_layout([desk(), desk()], now_s=NOW)
    with pytest.raises(OfficeTruthError):
        desk_state(desk(), now_s=float("nan"))
