"""Wave-14 museum_failures: package specialists, writer backoff,
query bounds, analytics, interchange, acknowledgement."""

from __future__ import annotations

import time

import pytest

import nomorals.museum_failures.analytics
import nomorals.museum_failures.corporation
import nomorals.museum_failures.interchange
import nomorals.museum_failures.lanes
import nomorals.museum_failures.ledger
import nomorals.museum_failures.model
import nomorals.museum_failures.state
import nomorals.museum_failures.writer
from nomorals import museum_failures as m


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    m.clear_failures()
    yield
    m.clear_failures()


def test_specialists_map_to_real_modules():
    for spec in m.SPECIALISTS.values():
        assert spec["module"].startswith("nomorals.museum_failures.")
    assert m.health()["specialists"] is m.SPECIALISTS


def test_record_never_raises_pathological_site_detail():
    class Bad:
        def __str__(self):
            raise RuntimeError("nope")

    entry = m.record_failure(Bad(), ValueError("x"), detail=Bad())
    assert entry.site == "unknown"
    assert "unprintable detail" in entry.message
    assert m.failure_count() == 1


def test_query_bounds_offset_prefix_fingerprint():
    for i in range(5):
        m.record_failure(f"site.{i % 2}", ValueError(f"e{i}"))
    assert m.query(limit=0) == []
    assert len(m.query(limit=2, offset=2)) == 2
    assert len(m.query(site_prefix="site.1")) == 2
    fp = m.recent_failures(1)[0].fingerprint
    assert len(m.query(fingerprint=fp)) == 1
    with pytest.raises(ValueError):
        m.query(offset=-1)
    with pytest.raises(ValueError):
        m.prune(keep_last=-1)


def test_failure_from_dict_rejects_nonfinite_and_empty():
    assert m.Failure.from_dict(
        {"ts": float("inf"), "site": "s", "exc_type": "E",
         "message": "m"}) is None
    assert m.Failure.from_dict(
        {"ts": 1, "site": " ", "exc_type": "E",
         "message": "m"}) is None
    assert m.Failure.from_dict("nope") is None
    failure = m.Failure(ts=1.0, site="s", exc_type="E", message="m")
    assert failure.fingerprint == failure.fingerprint
    assert failure.to_dict()["schema"] == m.FAILURE_SCHEMA


def test_writer_backoff_and_restart(monkeypatch):
    real_save = m._store.save
    monkeypatch.setattr(m._store, "save", lambda rows, total: False)
    m.record_failure("backoff.site", ValueError("x"))
    assert m.flush(timeout=2.0) is False
    health = m.writer_health()
    assert health["save_failures"] >= 1
    assert health["failure_streak"] >= 1
    monkeypatch.setattr(m._store, "save", real_save)
    m.restart_writer()
    assert m.flush(timeout=5.0) is True
    assert m.writer_health()["pending"] == 0
    assert m.writer_health()["failure_streak"] == 0


def test_analytics_trend_alerts_reports_retention():
    now = time.time()
    for i in range(3):
        m.record_failure("a.site", ValueError("same"))
    m.record_failure("b.site", KeyError("other"))
    trend = m.trend(bucket_s=3600, buckets=2, now=now + 10)
    assert trend["in_window"] == 4
    alert = m.alert_status(window_s=3600, threshold=2, now=now + 10)
    assert alert["firing"] and alert["count"] == 4
    assert alert["top_sites"][0] == {"site": "a.site", "count": 3}
    report = m.site_report("a.site")
    assert report["count"] == 3
    fp = report["groups"][0]["fingerprint"]
    assert m.fingerprint_report(fp)["count"] == 3
    plan = m.retention_plan(keep_last=1)
    assert plan["would_remove"] == 3
    assert m.failure_count() == 4  # dry run removed nothing


def test_acknowledge_export_import_dedup(tmp_path):
    m.record_failure("ack.site", ValueError("seen"))
    fp = m.recent_failures(1)[0].fingerprint
    assert m.acknowledge(fp)["known_in_ledger"]
    assert m.groups()[0]["acknowledged"] is True
    bundle = m.export_bundle(str(tmp_path / "bundle.json"))
    assert bundle["schema"] == 1 and bundle["total_ever"] == 1
    m.clear_failures()
    result = m.import_failures(bundle["failures"])
    assert result["imported"] == 1
    again = m.import_failures(bundle["failures"] + [{"bogus": 1}])
    assert again["imported"] == 0
    assert again["skipped_duplicate"] == 1
    assert again["skipped_malformed"] == 1
    assert m.failure_count() == 1
    assert m.unacknowledge(fp) is False  # cleared with ledger


def test_qa_proof_and_cli_actions():
    m.record_failure("real", ValueError("keep"))
    assert m.flush()
    before = m.failure_count()
    assert m.qa_self_check()["ok"]
    proof = m.self_proof(burst=60)
    assert proof["ok"] and all(proof["checks"].values())
    assert m.failure_count() == before
    for action in ("health", "recent", "groups", "metrics",
                   "trend", "alerts", "specialists"):
        assert m.main([action]) == 0
