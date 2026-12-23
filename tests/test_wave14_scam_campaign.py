"""Wave-14 scam intel: batch, campaign clustering, wiring."""

from __future__ import annotations

from nomorals.scam import department as dept
from nomorals.scam.intel import campaign as campaign_mod
from nomorals.scam.intel.campaign import (
    assess_batch,
    cluster_campaigns,
    enrich_assessment,
    explain,
)
from nomorals.scam.intel.store import VerdictStore

WALLET = "0x" + "cd" * 20


def test_batch_order_enrichment_and_clustering(tmp_path):
    texts = [
        f"URGENT verify your password at "
        f"http://secure-verify.example.xyz/login wallet {WALLET}",
        f"claim your prize, send gift card code, wallet {WALLET}",
        "Team lunch at noon tomorrow",
        "The meeting moved to 3pm, see you there",
    ]
    store = VerdictStore(tmp_path / "intel")
    results = assess_batch(texts, workers=4, store=store)
    assert len(results) == 4
    assert results[0]["score"] > results[2]["score"]
    assert WALLET in results[0]["indicators"]["eth_wallets"]
    campaigns = cluster_campaigns(results)
    assert campaigns[0]["size"] == 2
    assert WALLET in campaigns[0]["shared_indicators"]
    assert sum(c["size"] for c in campaigns) == 4
    assert store.stats()["verdicts"]  # persisted
    assert campaign_mod.assess_batch is assess_batch


def test_explain_states_evidence_and_gaps():
    result = enrich_assessment(
        "send me the otp code, verify your account now or "
        "lose access at http://paypa1.example/login")
    report = explain(result)
    assert report["evidence"]
    assert report["not_checked"]  # honesty about gaps
    assert "sender identity" in " ".join(report["not_checked"])
    assert report["summary"]


def test_department_wiring_health_qa_proof():
    for name in ("verdict_store", "identity", "campaign"):
        assert dept.SPECIALISTS[name]["module"].startswith(
            "nomorals.scam.intel.")
    health = dept.health()
    assert health["intel"]["specialists"] == [
        "verdict_store", "identity", "campaign"]
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"intel-homoglyph-domain", "intel-email-headers",
            "intel-campaign-clustering",
            "intel-owner-allow-wins"} <= names
    proof = dept.self_proof()
    assert proof["ok"]
