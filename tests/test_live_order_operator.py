"""Log180 live-order: doctor-only/out-of-order never completes."""

from __future__ import annotations

import hashlib

from nomorals.capability_ladder.live_proof import (
    LIVE_ORDER_STEPS,
    aggregate_live_proof_evidence,
    evaluate_live_order_sequence,
    make_probe_record,
)

HEAD = "6c49b40d3fc3473881b57bee2440a9fa61cd676b"
REPO = "Oluwacutyp/nomorals-2.0"
NOW = 1_800_000_000.0


def _receipts(**over):
    out = []
    for index, step in enumerate(LIVE_ORDER_STEPS):
        receipt = {"step": step, "seat": "stephanie", "repo": REPO,
                   "head_sha": HEAD, "ok": True,
                   "checked_at": NOW - 600 + index * 60,
                   "evidence_sha256": hashlib.sha256(
                       step.encode()).hexdigest()}
        receipt.update(over.get(step, {}))
        out.append(receipt)
    return out


def _eval(receipts):
    return evaluate_live_order_sequence(
        repo=REPO, head_sha=HEAD, receipts=receipts, now=NOW)


def test_complete_sequence_alone_never_live():
    verdict = _eval(_receipts())
    assert verdict["verdict"] == "sequence_complete"
    assert verdict["sequence_complete"] is True
    assert verdict["live_proven"] is False
    assert verdict["live_allowed"] is False
    assert verdict["missing"] == []


def test_doctor_only_sequence_broken():
    verdict = _eval(_receipts()[-1:])
    assert verdict["sequence_complete"] is False
    assert "update_missing" in verdict["missing"]
    assert "sequence_broken:update_before_doctor" in verdict["missing"]


def test_out_of_order_and_stale_named():
    receipts = _receipts(wa={"checked_at": NOW - 5000})
    verdict = _eval(receipts)
    assert verdict["sequence_complete"] is False
    assert any(m.startswith("sequence_broken:out_of_order")
               for m in verdict["missing"])
    stale = _eval(_receipts(tg={"checked_at": NOW - 7 * 3600}))
    assert "tg_stale" in stale["missing"]


def test_binding_wrong_seat_cross_repo_stale_head():
    assert "wa_wrong_seat" in _eval(
        _receipts(wa={"seat": "anyone"}))["missing"]
    assert "tg_cross_repo" in _eval(_receipts(
        tg={"repo": "Oluwacutyp/goldenswing"}))["missing"]
    assert "media_stale_head" in _eval(_receipts(
        media={"head_sha": "a" * 40}))["missing"]
    assert "canary_repo_unbound" in _eval(_receipts(
        canary={"repo": None}))["missing"]


def test_aggregator_requires_sequence():
    records = {
        "provider": make_probe_record(
            "provider", evidence="p", checked_at=NOW,
            provider="x", model="y"),
        "deployment": make_probe_record(
            "deployment", evidence="d", checked_at=NOW,
            environment="prod", version=HEAD),
        "surface": make_probe_record(
            "surface", evidence="s", checked_at=NOW,
            surface="doctor", account_label="stephanie"),
    }
    runs = [{"id": 1 + i, "name": name, "repo": REPO,
             "head_branch": "main", "event": "push",
             "head_sha": HEAD, "status": "completed",
             "conclusion": "success"}
            for i, name in enumerate(("ci", "Registry measurement"))]
    args = {"repo": REPO, "head_sha": HEAD, "ci_runs": runs,
            "probe_records": records,
            "stephanie_tap": {"seat": "stephanie", "head_sha": HEAD,
                              "ok": True, "surface": "doctor",
                              "checked_at": NOW,
                              "evidence_sha256": hashlib.sha256(
                                  b"doctor").hexdigest()},
            "operator_preflight": {"head_sha": HEAD, "ready": True,
                                   "actuated": False},
            "now": NOW}
    doctor_only = aggregate_live_proof_evidence(
        **args, live_order_receipts=_receipts()[-1:])
    assert doctor_only["live_proven"] is False
    assert any(m.startswith("live_order_sequence_broken")
               for m in doctor_only["missing"])
    full = aggregate_live_proof_evidence(
        **args, live_order_receipts=_receipts())
    assert full["verdict"] == "live_proven"
    assert full["missing"] == []


def test_garbage_secret_bad_input_no_echo():
    secret = "ghp_" + "A" * 30
    for receipts in ("nope", [{"step": secret}],
                     [dict(_receipts()[0], seat=secret)],
                     [dict(_receipts()[0], live_allowed=True)]):
        verdict = _eval(receipts)
        assert verdict["verdict"] == "bad_input"
        assert secret not in repr(verdict)
