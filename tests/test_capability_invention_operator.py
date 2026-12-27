"""Capability-invention operator: plans bind head/seats, never mint live."""

from nomorals.agents.capability_invention import (
    plan_capability_invention,
)

HEAD = "b" * 40
KW = dict(repo="Oluwacutyp/nomorals-2.0", head_sha=HEAD,
          author_id="striker", reviewer_id="merlin",
          breaker_id="vrede")


def test_build_plan_accepted_distinct_seats_exact_head_never_live():
    out = plan_capability_invention(
        {"capability": "roundtable_relay",
         "needs": ["shared_room", "equal_seats", "deploy_preflight"]},
        [], **KW)
    assert out["status"] == "plan_accepted"
    assert out["solver_verdict"] == "build_new_organ"
    assert out["head_sha"] == HEAD
    assert out["live_allowed"] is False
    assert out["green"] is False
    assert out["ready"] is False
    assert any(HEAD in item for item in out["proof_obligations"])


def test_dangerous_steps_approval_required_categories_only():
    out = plan_capability_invention(
        {"capability": "auto_trader",
         "needs": ["spend_money", "live_unlock", "shared_room"]},
        [], **KW)
    assert out["status"] == "approval_required"
    assert out["approval_categories"] == ["live_unlock", "spend"]
    assert "spend_money" not in str(out)
    assert "live_unlock" not in str(out["reasons"])
    assert out["ready"] is False


def test_secret_and_garbage_refuse_without_echo():
    secret = "sk-live-EXAMPLESECRETVALUE"
    out = plan_capability_invention(
        {"capability": secret, "needs": ["shared_room"]}, [], **KW)
    assert out["status"] == "bad_input"
    assert out["field"] == "bad_input:capability"
    assert "EXAMPLESECRETVALUE" not in str(out)
    bad_head = plan_capability_invention(
        {"capability": "relay", "needs": ["shared_room"]}, [],
        **{**KW, "head_sha": "not-a-head-EXAMPLE"})
    assert bad_head["field"] == "bad_input:head_sha"
    assert "EXAMPLE" not in str(bad_head)


def test_self_seats_and_stale_baseline_named_incomplete():
    out = plan_capability_invention(
        {"capability": "relay", "needs": ["shared_room"]}, [],
        **{**KW, "breaker_id": "striker",
           "baseline_head": "a" * 40})
    assert out["status"] == "incomplete"
    assert "self_break_refused" in out["reasons"]
    assert "stale_baseline" in out["reasons"]
    assert out["live_allowed"] is False


def test_claimed_live_unproven_and_honest_blocker_never_plan():
    claimed = plan_capability_invention(
        {"capability": "relay", "needs": ["shared_room"]}, [],
        claimed_status="live", **KW)
    assert claimed["status"] == "incomplete"
    assert claimed["reasons"] == ["claimed_ready_unproven"]
    blocked = plan_capability_invention(
        {"capability": "relay", "needs": ["shared_room"]},
        [{"name": "room_api", "provides": ["shared_room"],
          "state": "registered", "trust": "trusted",
          "health": "ok", "credential": "missing"}],
        **KW)
    assert blocked["status"] == "blocked"
    assert blocked["blocker_kind"] == "credential_missing"
    assert blocked["ready"] is False
