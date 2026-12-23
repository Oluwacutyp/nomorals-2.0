"""Wave-13 museum_failures: writer lane, groups, prune, learning."""

from __future__ import annotations

import time
import typing

import pytest

from nomorals import museum_failures as m


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    m.clear_failures()
    yield
    m.clear_failures()


def test_record_never_raises_and_returns_entry():
    class Pathological(Exception):
        def __str__(self):
            raise RuntimeError("cannot print")

    entry = m.record_failure("site", Pathological())
    assert "unprintable" in entry.message
    entry = m.record_failure(None, ValueError("x"), detail="ctx")
    assert entry.site == "unknown" and "[ctx]" in entry.message
    assert m.failure_count() == 2


def test_burst_recording_is_fast_and_flush_is_durable(tmp_path):
    started = time.perf_counter()
    for i in range(600):
        m.record_failure("burst", ValueError(f"e{i % 5}"))
    record_s = time.perf_counter() - started
    # Old design: full-ledger rewrite+fsync per record (~4.7 s here).
    assert record_s < 1.0
    assert m.flush(timeout=10.0)
    persistence = m.metrics()["persistence"]
    assert persistence["pending"] == 0
    assert persistence["saves"] < 50  # coalesced, not 600 saves
    # Durable on disk: a fresh load sees the same ledger.
    rows, total = m._store.load()
    assert total == 600 and len(rows) == 600


def test_groups_query_and_metrics_are_honest():
    for _ in range(3):
        m.record_failure("a.site", ValueError("same"))
    m.record_failure("b.site", KeyError("other"))
    grouped = m.groups()
    assert grouped[0]["count"] == 3
    assert grouped[0]["site"] == "a.site"
    assert grouped[0]["first_seen"] <= grouped[0]["last_seen"]
    assert len(m.query(site="a.site")) == 3
    assert len(m.query(exc_type="KeyError")) == 1
    assert len(m.query(contains="SAME")) == 3
    census = m.metrics()
    assert census["total"] == 4 and census["kept"] == 4
    assert census["by_site"] == {"a.site": 3, "b.site": 1}
    assert census["distinct_fingerprints"] == 2
    assert census["last_hour"] == 4


def test_prune_keeps_ever_count_and_survives_reload():
    for i in range(50):
        m.record_failure("p", ValueError(str(i)))
    assert m.flush()
    result = m.prune(keep_last=10)
    assert result["removed"] == 40 and result["kept"] == 10
    assert m.failure_count() == 50  # ever-count preserved
    rows, total = m._store.load()
    assert total == 50 and len(rows) == 10  # no merge resurrection
    # Writer lane after prune cannot resurrect either.
    m.record_failure("p", ValueError("new"))
    assert m.flush()
    rows, _ = m._store.load()
    assert len(rows) == 11


def test_recent_is_newest_first_and_bounded():
    for i in range(10):
        m.record_failure("r", ValueError(str(i)))
    recent = m.recent_failures(3)
    assert [f.message for f in recent] == ["9", "8", "7"]
    assert len(m.recent_failures(None)) == 10
    assert m.recent_failures(0) == []


def test_format_sanitizes_and_truncates():
    m.record_failure("fmt", ValueError("line1\nline2 " + "x" * 500))
    text = m.format_failures(5)
    lines = text.splitlines()
    assert len(lines) == 2  # header + one entry, no forged lines
    assert len(lines[1]) < 300


def test_learning_records_failure_true_label():
    from nomorals.core import department_learning as dl

    before = dl.department_learning_stats("museum_failures")
    m.record_failure("learn.site", RuntimeError("teach"))
    after = dl.department_learning_stats("museum_failures")
    assert after["total"] >= before["total"] + 1
    assert after["failures"] >= before["failures"] + 1
    assert m.metrics()["actions"]["museum_failure"]["failure"] >= 1
    assert m.learning_stats()["shared"]["known"]


def test_qa_non_destructive_and_proof_net_zero():
    m.record_failure("real", ValueError("keep me"))
    assert m.flush()
    before = m.failure_count()
    assert m.qa_self_check()["ok"]
    assert m.failure_count() == before
    proof = m.self_proof(burst=60)
    assert proof["ok"]
    assert proof["burst"]["records_per_s"] > 1000
    assert m.failure_count() == before
    assert any(f.site == "real" for f in m.recent_failures(5))
    assert m.health()["status"] == "ok"
    assert m.main(["health"]) == 0
    assert m.main(["recent"]) == 0


def test_typing_and_fingerprint_round_trip():
    hints = typing.get_type_hints(m.record_outcome)
    assert hints["action"] is str
    failure = m.Failure(ts=1.0, site="s", exc_type="E", message="m")
    assert m.Failure.from_dict(failure.to_dict()) == failure
    assert failure.fingerprint.startswith("s:E:")
    assert m.Failure.from_dict({"bogus": 1}) is None
    assert m.resolve_workers(0, items=500) >= 500
    assert m.parallel_map(lambda n: n + 1, range(20), workers=4) == \
        list(range(1, 21))
