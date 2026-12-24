"""Wave 62 drill-gap closures: production guards + honest proof.

Each closed gap is proven three ways: the production code exists
and is wired to a real caller, the discriminating case is refused,
and the clean case passes (no over-block).  Clock stays proven_with_gap — named, not silently
claimed; deploy closed wave 64 (all-components census).
"""
import threading

import pytest

from nomorals.anticipation.drill_wiring import GUARD_CLAIMS, probe_live_guard

CLOSED = [
    "duplicate_delivery", "partial_failure_fanout", "wedged_dependency",
    "retry_storm", "schema_or_contract_drift", "poison_input",
    "irreversible_without_journal", "quota_or_budget_cliff",
    "replay_after_restart", "wrong_recipient_resolution",
    "deploy_half_applied",  # closed wave 64
]
REMAINING_GAPS = ["clock_and_expiry_skew"]  # deploy closed wave 64


def test_gap_ledger_is_exactly_the_remaining_one():
    gapped = {m for m, c in GUARD_CLAIMS.items() if c.gap}
    assert gapped == set(REMAINING_GAPS)
    for mech in CLOSED:
        assert GUARD_CLAIMS[mech].gap == "", mech


@pytest.mark.parametrize("mech", CLOSED + REMAINING_GAPS)
def test_live_probe_discriminates_and_clean_passes(mech):
    result = probe_live_guard(mech)
    assert result.clean_passed, (mech, result.detail)
    assert result.held, (mech, result.detail)


# -- 1. retry_storm: shared per-dependency registry --------------------

def test_retry_budget_registry_shares_one_bucket_per_dependency():
    from nomorals.core.retry import RetryBudgetRegistry
    registry = RetryBudgetRegistry(retry_ratio=0.1, min_tokens=20.0)
    assert registry.get("telegram") is registry.get("Telegram")
    assert registry.get("telegram") is not registry.get("whatsapp")
    budget = registry.get("telegram")
    allowed = sum(1 for _ in range(200)
                  if (budget.before_call(), budget.allow_retry())[1])
    assert allowed < 40
    assert budget.as_dict()["retries_denied"] > 0


def test_send_retry_draws_shared_registry_bucket():
    from nomorals.core.retry import (reset_shared_retry_budgets,
                                     shared_retry_budget)
    from nomorals.social.chat.send_retry import (get_retry_budget,
                                                 reset_retry_budgets)
    reset_retry_budgets()
    try:
        assert get_retry_budget("wave62") is get_retry_budget("WAVE62")
        assert get_retry_budget("wave62") is shared_retry_budget(
            "social.chat.send:wave62")
        assert get_retry_budget("wave62") is not get_retry_budget("other62")
    finally:
        reset_retry_budgets()
        reset_shared_retry_budgets()


# -- 2. partial_failure_fanout: resume-failed-only ---------------------

def _store():
    from nomorals.anticipation.drill_wiring import _FakeDB
    from nomorals.storage.delivery_records import DeliveryRecordStore
    return DeliveryRecordStore(_FakeDB())


def test_fanout_resume_failed_only_exactly_once():
    store = _store()
    legs = store.begin_fanout("f1", [
        {"leg_key": k, "artifact_id": f"a:{k}"} for k in "abc"])
    # Re-begin is idempotent: no duplicate legs.
    again = store.begin_fanout("f1", [
        {"leg_key": k, "artifact_id": f"a:{k}"} for k in "abc"])
    assert [l.id for l in legs] == [l.id for l in again]
    store.complete_transfer(legs[0].id, ok=True, send_ref="m0")
    store.complete_transfer(legs[1].id, ok=False, error="boom")
    sent = []
    result = store.resume_fanout(
        "f1", lambda e: sent.append(e.detail["leg_key"])
        or (True, "m1", ""))
    assert sent == ["b"]
    assert result.delivered == ["b"]
    assert result.skipped_delivered == ["a"]
    assert result.skipped_in_flight == ["c"]
    # Second resume sends nothing (exactly-once per failure).
    assert store.resume_fanout("f1", lambda e: sent.append("x")).resumed == []
    assert sent == ["b"]


def test_fanout_resume_concurrent_claims_send_once(tmp_path):
    # Real Database (thread-safe) — concurrent resumes race the claim.
    from nomorals.storage.db import Database
    from nomorals.storage.delivery_records import DeliveryRecordStore
    db = Database(str(tmp_path / "fanout.db"))
    store = DeliveryRecordStore(db)
    legs = store.begin_fanout("f2", [{"leg_key": "a",
                                      "artifact_id": "a:a"}])
    store.complete_transfer(legs[0].id, ok=False, error="boom")
    sent = []
    barrier = threading.Barrier(4)

    def resume():
        barrier.wait(timeout=10)
        store.resume_fanout(
            "f2", lambda e: sent.append(1) or (True, "m", ""))

    threads = [threading.Thread(target=resume) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    db.close()
    assert sent == [1]


def test_fanout_leg_contract_drift_refused():
    from nomorals.core.contracts import ContractError
    store = _store()
    with pytest.raises(ContractError):
        store.begin_fanout("f3", [{"leg_key": "a"}])  # no artifact_id


# -- 3. poison_input: shared intake guard ------------------------------

def test_intake_guard_bytes_and_depth_and_owner_override(monkeypatch):
    from nomorals.core.intake import IntakeLimits, check_intake
    assert check_intake('{"a": [1]}', source="json").ok
    deep = check_intake("[" * 200 + "]" * 200, source="json")
    assert not deep.ok and "depth" in deep.reason
    big = check_intake("x" * 100, source="json",
                       limits=IntakeLimits(max_bytes=10))
    assert not big.ok and "bytes" in big.reason
    # Depth inside strings is not nesting.
    assert check_intake('{"a": "[[[[[[[["}', source="json").ok
    # Owner override 0 = unlimited: never caged.
    monkeypatch.setenv("NM_CORE_INTAKE_MAX_DEPTH", "0")
    assert check_intake("[" * 5000, source="json").ok


def test_intake_wired_into_decoder_jsonutil_http():
    from nomorals.core.decoder import analyze
    from nomorals.core.http import HttpResponse, RequestError
    from nomorals.core.jsonutil import extract_json, parse_lenient
    assert analyze('{"a": 1}').best is not None
    refused = analyze("[" * 600 + "]" * 600)
    assert refused.best is None and refused.refusals
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json("[" * 200 + "]" * 200) is None
    assert parse_lenient("[" * 200 + "]" * 200) is None
    assert HttpResponse(200, b'{"a": 1}').json() == {"a": 1}
    with pytest.raises(RequestError):
        HttpResponse(200, ("[" * 200 + "]" * 200).encode()).json()


# -- 4. quota_or_budget_cliff: whole-action preflight ------------------

def _token(**kw):
    from nomorals.core.egress import EgressToken

    class _Registry:
        def record_issuance(self, *a, **k):
            return None
    kw.setdefault("max_requests", 2)
    kw.setdefault("max_bytes", 100)
    return EgressToken.mint("wave62", domains=("example.com",),
                            registry=_Registry(), **kw)


def test_whole_action_preflight_refuses_before_any_leg():
    from nomorals.core.egress import (ActionLeg, EgressClient,
                                      EgressDenied)
    token = _token()
    legs = [ActionLeg(f"l{i}", url="https://example.com/a",
                      expected_bytes=10) for i in range(3)]
    verdict = token.preflight_action(legs)
    assert not verdict.allowed and verdict.problems
    assert token.requests_used == 0 and token.bytes_used == 0
    assert token.preflight_action(legs[:2]).allowed

    class Counting(EgressClient):
        def __init__(self):
            self.calls = 0

        def fetch(self, *a, **kw):
            self.calls += 1
            raise AssertionError("leg ran past preflight")

    client = Counting()
    with pytest.raises(EgressDenied):
        client.fetch_many(token, [{"url": "https://example.com/a"}] * 3)
    assert client.calls == 0 and token.requests_used == 0


def test_reservation_charges_atomically_and_refunds_unspent():
    from nomorals.core.egress import ActionLeg
    token = _token()
    legs = [ActionLeg(f"l{i}", url="https://example.com/a",
                      expected_bytes=10) for i in range(2)]
    assert token.reserve_action(legs).allowed
    # Second action sees the true remaining budget: cliff named now.
    assert not token.reserve_action(legs[:1]).allowed
    token.consume_request()
    token.consume_bytes(10)
    refunded = token.release_reservation()
    assert refunded == {"requests": 1, "bytes": 10}
    assert token.requests_used == 1 and token.bytes_used == 10


# -- 5. duplicate / replay: durable ledgers on tmp DB ------------------

def test_durable_ledgers_survive_restart(tmp_path):
    from nomorals.agents.partner.command_claims import (
        DurableCommandClaimLedger, DurableConversationClaimLedger)
    from nomorals.storage.db import Database
    db = Database(str(tmp_path / "claims.db"))
    try:
        conv = DurableConversationClaimLedger(db, window_s=3600)
        assert conv.claim("tg:g:hash", "bot", now=1000.0)
        assert not conv.claim("tg:g:hash", "userbot", now=1001.0)
        cmd = DurableCommandClaimLedger(db, window_s=3600)
        assert cmd.claim("telegram:g:1", "bot", now=1000.0)
    finally:
        db.close()
    db = Database(str(tmp_path / "claims.db"))  # restart
    try:
        cmd = DurableCommandClaimLedger(db, window_s=3600)
        assert not cmd.claim("telegram:g:1", "userbot", now=1100.0)
        assert cmd.claim("telegram:g:2", "userbot", now=1100.0)
    finally:
        db.close()


# -- 6. others ----------------------------------------------------------

def test_wedged_liveness_decision():
    from nomorals.core.progress import ProgressLedger
    led = ProgressLedger()
    ident = threading.get_ident()
    led.register(ident, unit="rows", total=10)
    try:
        led.observe("rows", 5)
        snap = led.snapshot(ident)
        assert led.liveness(ident, silence_window_s=30,
                            now=snap["updated_at"] + 5,
                            last_seen_units={}).progressing
        assert led.liveness(ident, silence_window_s=30,
                            now=snap["updated_at"] + 31,
                            last_seen_units={"rows": 5}).wedged
        assert led.liveness(ident + 424242,
                            silence_window_s=30).status == "unknown"
    finally:
        led.unregister(ident)


def test_contract_validator_names_every_drift():
    from nomorals.core.contracts import (Contract, ContractError, Field,
                                         require_payload, validate_payload)
    contract = Contract("msg", {
        "kind": Field("str", enum=("send", "edit")),
        "n": Field("int", required=False, min_value=1),
        "meta": Field("dict", required=False, contract=Contract(
            "meta", {"tag": Field("str")})),
    })
    assert validate_payload(contract, {"kind": "send", "n": 1}) == []
    errors = validate_payload(
        contract, {"kind": "delete", "n": True, "meta": {},
                   "extra": 1})
    assert len(errors) >= 4
    with pytest.raises(ContractError):
        require_payload(contract, {"kind": "send", "n": 0})


def test_irreversible_gate_journal_first():
    from nomorals.storage.delivery_records import IrreversibleRefused
    store = _store()
    calls = []
    result = store.run_irreversible(
        "e1", kind="send", effect=lambda: calls.append(1) or "r",
        result_ref=lambda v: v)
    assert result.state == "done" and calls == [1]
    with pytest.raises(IrreversibleRefused):
        store.run_irreversible("e1", kind="send",
                               effect=lambda: calls.append(2))
    assert calls == [1]
    # Failed effect is journalled failed; retry needs a new key.
    def boom():
        raise RuntimeError("nope")
    with pytest.raises(RuntimeError):
        store.run_irreversible("e2", kind="send", effect=boom)
    assert store.irreversible_state("e2")["state"] == "failed"


def test_deploy_handshake_registered_components():
    from nomorals.agents.partner.command_claims import (check_peer_stamp,
                                                        claim_build_stamp)
    from nomorals.version import component_stamps, verify_handshake
    assert check_peer_stamp(claim_build_stamp())["compatible"]
    assert not check_peer_stamp("dupfix6-p1")["compatible"]
    assert not check_peer_stamp("")["compatible"]
    assert verify_handshake(component_stamps()).compatible
    assert not verify_handshake(
        {}, required=["command_claims"]).compatible
    # Wave 64: every census component registers — gap closed.
    assert GUARD_CLAIMS["deploy_half_applied"].gap == ""


def test_wrong_recipient_person_stable_id(tmp_path):
    from nomorals.community.member_registry import MemberRegistry
    registry = MemberRegistry(path=tmp_path / "members.db")
    try:
        sam = registry.observe_activity(
            "tg:g", platform="telegram", user_id="42", name="Sam",
            at=1000.0)
        namesake = registry.observe_activity(
            "tg:g", platform="telegram", user_id="99", name="Sam",
            at=1001.0)
        renamed = registry.observe_activity(
            "tg:g", platform="telegram", user_id="42", name="Samuel",
            at=1002.0)
        assert sam["canonical_id"] != namesake["canonical_id"]
        assert renamed["canonical_id"] == sam["canonical_id"]
    finally:
        registry.close()


def test_clock_wall_skew_does_not_move_monotonic():
    from nomorals.core.clock import FakeClock
    fake = FakeClock(start=1000.0)
    deadline = fake.monotonic() + 60
    fake.skew_wall(-3600)
    assert fake.now() < 1000.0
    assert fake.monotonic() < deadline
    fake.advance(61)
    assert fake.monotonic() >= deadline
    assert GUARD_CLAIMS["clock_and_expiry_skew"].gap
