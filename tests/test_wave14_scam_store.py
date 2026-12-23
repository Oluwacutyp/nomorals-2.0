"""Wave-14 scam intel: durable verdict store, feedback, lists."""

from __future__ import annotations

from nomorals.scam.intel import store as store_mod
from nomorals.scam.intel.store import VerdictStore, text_hash


def _result(verdict="suspicious", score=0.9):
    return {"verdict": verdict, "score": score,
            "flags": ["credential_request"], "kind": "message"}


def test_journal_feedback_precision_recall(tmp_path):
    store = VerdictStore(tmp_path / "intel")
    scam_text = "send me the otp code now"
    legit_text = "lunch tomorrow at noon"
    store.record_verdict(_result(), text=scam_text,
                         indicators=["evil.example"])
    store.record_verdict(_result("ok", 0.0), text=legit_text)
    store.record_verdict(_result("suspicious", 0.8),
                         text="actually fine message")
    assert store.record_feedback(text_hash(scam_text), "scam")
    assert store.record_feedback(text_hash(legit_text), "legit")
    assert store.record_feedback(
        text_hash("actually fine message"), "legit")
    assert not store.record_feedback("x", "bogus-label")
    stats = store.stats()
    assert stats["verdicts"] == {"ok": 1, "suspicious": 2}
    assert stats["labelled_verdicts"] == 3
    assert stats["precision"] == 0.5  # 1 tp, 1 fp
    assert stats["recall"] == 1.0
    # Body never persisted, only hash.
    journal = (tmp_path / "intel" / "verdicts.jsonl").read_text()
    assert "otp code" not in journal
    assert text_hash(scam_text) in journal
    assert store_mod.STORE_SCHEMA == 1


def test_allow_block_owner_override_and_persistence(tmp_path):
    store = VerdictStore(tmp_path / "intel")
    store.allow("Known.Example", reason="owner known sender")
    assert store.list_verdict("known.example") == "allow"
    overridden = store.apply_lists(_result(), ["known.example"])
    assert overridden["verdict"] == "ok"
    assert overridden["heuristic_verdict"] == "suspicious"
    assert overridden["owner_override"] == "allow"
    store.block("evil.example", reason="confirmed")
    blocked = store.apply_lists(_result("ok", 0.0),
                                ["evil.example"])
    assert blocked["verdict"] == "suspicious"
    reopened = VerdictStore(tmp_path / "intel")
    assert reopened.list_verdict("known.example") == "allow"
    assert reopened.list_verdict("evil.example") == "block"
    assert reopened.unlist("evil.example")
    assert reopened.list_verdict("evil.example") is None


def test_rotation_and_corrupt_recovery(tmp_path):
    store = VerdictStore(tmp_path / "intel", max_bytes=500, keep=2)
    for n in range(30):
        store.record_verdict(_result(), text=f"message {n}")
    assert store.rotations >= 1
    with store.journal_path.open("a", encoding="utf-8") as handle:
        handle.write("{corrupt\n")
    stats = store.stats()
    assert stats["verdicts"]["suspicious"] >= 1
    assert any("corrupt" in item for item in stats["recovery"])
    (tmp_path / "intel" / "lists.json").write_text(
        "{corrupt", encoding="utf-8")
    rebuilt = VerdictStore(tmp_path / "intel")
    assert any("quarantined" in item for item in rebuilt.recovery)
