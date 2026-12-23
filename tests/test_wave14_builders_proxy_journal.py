"""Wave-14 builders_proxy traffic: durable access journal."""

from __future__ import annotations

from nomorals.builders_proxy.traffic import journal
from nomorals.builders_proxy.traffic.journal import (
    AccessJournal,
    aggregate_records,
    percentile,
)


def test_append_aggregate_and_filters(tmp_path):
    log = AccessJournal(tmp_path / "access.jsonl")
    for n in range(10):
        log.append(method="GET", path=f"/a/{n}", route="/a",
                   status=200 if n < 8 else 502,
                   latency_ms=float(n * 10),
                   backend="127.0.0.1:8001", bytes_sent=100)
    agg = log.aggregate()
    assert agg["total"] == 10 and agg["errors"] == 2
    assert agg["error_rate"] == 0.2
    assert agg["status_classes"] == {"2xx": 8, "5xx": 2}
    assert agg["bytes_total"] == 1000
    assert agg["latency_ms"]["max"] == 90.0
    assert log.aggregate(status_min=500)["total"] == 2
    assert log.aggregate(route_prefix="/nope")["total"] == 0
    # Durable: a fresh object reads the same truth.
    assert AccessJournal(log.path).aggregate()["total"] == 10


def test_rotation_retention_and_recovery(tmp_path):
    log = AccessJournal(tmp_path / "access.jsonl",
                        max_bytes=500, keep=2)
    for n in range(40):
        log.append(path=f"/x/{n}", route="/x", status=200,
                   latency_ms=1.0)
    assert log.rotations >= 1
    stats = log.stats()
    assert len(stats["files"]) <= 3  # current + keep=2 rotated
    with log.path.open("a", encoding="utf-8") as handle:
        handle.write("{corrupt line\n")
    agg = log.aggregate()
    assert agg["total"] >= 1
    assert any("corrupt" in item for item in agg["recovery"])


def test_percentile_and_pure_aggregate():
    assert percentile([], 95) == 0.0
    assert percentile([float(n) for n in range(1, 101)], 50) == 50.0
    assert percentile([float(n) for n in range(1, 101)], 99) == 99.0
    agg = aggregate_records([
        {"status": 404, "route": "/missing", "method": "POST"}])
    assert agg["status_classes"] == {"4xx": 1}
    assert agg["errors"] == 0  # 4xx is not a backend error
    assert journal.JOURNAL_SCHEMA == 1
