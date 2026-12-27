"""Exact-head live-proof aggregator: every leg binds one head or the
verdict names the missing leg.  Landed/queued/stale is never live."""

from __future__ import annotations

import hashlib
import time

from nomorals.capability_ladder.live_proof import (
    aggregate_live_proof_evidence,
    make_probe_record,
)

HEAD = "d9cbcc935da30988080f65c3f756e61b106fc121"
REPO = "Oluwacutyp/nomorals-2.0"
NOW = 1_800_000_000.0


def _records(version=HEAD, account="stephanie"):
    return {
        "provider": make_probe_record(
            "provider", evidence="p", checked_at=NOW,
            provider="prov", model="m"),
        "deployment": make_probe_record(
            "deployment", evidence="d", checked_at=NOW,
            environment="prod", version=version),
        "surface": make_probe_record(
            "surface", evidence="s", checked_at=NOW,
            surface="whatsapp", account_label=account),
    }


def _runs(status="completed", conclusion="success", head=HEAD,
          repo=REPO):
    return [{"name": name, "head_sha": head, "status": status,
             "conclusion": conclusion, "repo": repo}
            for name in ("ci", "Registry measurement")]


def _tap(**over):
    tap = {"seat": "stephanie", "head_sha": HEAD, "ok": True,
           "surface": "whatsapp", "checked_at": NOW,
           "evidence_sha256": hashlib.sha256(b"tap").hexdigest()}
    tap.update(over)
    return tap


def _preflight(**over):
    pre = {"ready": True, "head_sha": HEAD, "actuated": False}
    pre.update(over)
    return pre


def _agg(**over):
    args = {"repo": REPO, "head_sha": HEAD, "ci_runs": _runs(),
            "probe_records": _records(), "stephanie_tap": _tap(),
            "operator_preflight": _preflight(), "now": NOW}
    args.update(over)
    return aggregate_live_proof_evidence(**args)


def test_all_legs_exact_head_live_proven():
    verdict = _agg()
    assert verdict["verdict"] == "live_proven"
    assert verdict["live_proven"] is True
    assert verdict["live_allowed"] is False
    assert verdict["missing"] == []


def test_seed_gap_records_alone_never_live():
    # Fresh records naming a garbage version + arbitrary account reach
    # the probe ceiling, but without exact CI/tap/preflight and with
    # the deployment unbound to the head, nothing is live-proven.
    verdict = _agg(ci_runs=[],
                   probe_records=_records(version="garbage-old",
                                          account="anyone"),
                   stephanie_tap=None, operator_preflight=None)
    assert verdict["live_proven"] is False
    assert "deployment_version_not_exact_head" in verdict["missing"]
    assert "stephanie_tap_missing" in verdict["missing"]
    assert "operator_preflight_missing" in verdict["missing"]


def test_queued_cancelled_stale_cross_repo_named():
    queued = _agg(ci_runs=_runs(status="queued", conclusion=None))
    assert queued["live_proven"] is False
    assert "ci_pending:ci" in queued["missing"]
    cancelled = _agg(ci_runs=_runs(conclusion="cancelled"))
    assert "ci_not_success:ci" in cancelled["missing"]
    stale = _agg(ci_runs=_runs(head="b1c2fb82" + "0" * 32))
    assert "ci_stale_head:ci" in stale["missing"]
    cross = _agg(ci_runs=_runs(repo="Oluwacutyp/goldenswing"))
    assert "ci_cross_repo:ci" in cross["missing"]


def test_tap_and_preflight_binding():
    assert "stephanie_tap_wrong_seat" in _agg(
        stephanie_tap=_tap(seat="anyone"))["missing"]
    assert "stephanie_tap_stale" in _agg(
        stephanie_tap=_tap(checked_at=NOW - 7 * 3600))["missing"]
    assert "stephanie_tap_stale_head" in _agg(
        stephanie_tap=_tap(head_sha="b1c2fb82" + "0" * 32))["missing"]
    assert "operator_preflight_not_ready" in _agg(
        operator_preflight=_preflight(ready=False))["missing"]
    assert "operator_preflight_actuated" in _agg(
        operator_preflight=_preflight(actuated=True))["missing"]


def test_garbage_and_secret_bad_input_no_echo():
    secret = "ghp_" + "A" * 30
    for over in ({"repo": secret}, {"head_sha": "short"},
                 {"ci_runs": "nope"},
                 {"stephanie_tap": {"seat": secret}},
                 {"operator_preflight": {"live_allowed": True}}):
        verdict = _agg(**over)
        assert verdict["verdict"] == "bad_input", over
        assert verdict["live_proven"] is False
        assert secret not in repr(verdict)
