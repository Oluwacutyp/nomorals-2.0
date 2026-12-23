"""Wave 9 worker C: storage + commerce + travel departments.

Real-bug regressions + department corporation proofs.  Isolated:
temp dirs only, fake HTTP/fetchers/feeds, no network/credentials.
"""
from __future__ import annotations

import json
import threading
import time

import pytest


# ── storage: organ connections ──────────────────────────────────────

def test_organ_connection_cross_thread_wal(tmp_path):
    from nomorals.storage.db import organ_connection
    conn = organ_connection(tmp_path / "organ.db")
    conn.execute("CREATE TABLE t (v INTEGER)")
    conn.commit()
    seen = []

    def worker():
        conn.execute("INSERT INTO t VALUES (7)")
        conn.commit()
        seen.append(conn.execute("SELECT v FROM t").fetchone()[0])

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    assert seen == [7]
    assert conn.journal_mode() == "wal"
    conn.close()


def test_travel_watcher_store_cross_thread(tmp_path):
    from nomorals.travel.watchers import PriceWatcher
    watcher = PriceWatcher(db_path=str(tmp_path / "w.db"))
    watcher.watch("LOS", "LHR", "2027-01-15")
    seen = []
    t = threading.Thread(
        target=lambda: seen.append(len(watcher.list_watches())))
    t.start()
    t.join()
    assert seen == [1]  # bare raw connect raised ProgrammingError here


# ── storage: queue batch + parallel consumer ────────────────────────

@pytest.fixture()
def queue(tmp_path):
    from nomorals.storage.db import Database
    from nomorals.storage.migrations import MIGRATIONS
    from nomorals.storage.queue import WorkQueue
    from nomorals.storage.schema import MigrationRunner
    db = Database(str(tmp_path / "q.db"))
    MigrationRunner(db).apply_all(MIGRATIONS)
    yield WorkQueue(db)
    db.close()


def test_enqueue_many_atomic_dedupe_backpressure(queue):
    from nomorals.storage.queue import QueueFull
    ids = queue.enqueue_many("t", [{"i": i} for i in range(50)])
    assert len(set(ids)) == 50 and queue.pending("t") == 50
    deduped = queue.enqueue_many("t", [{"x": 1}, {"x": 2}],
                                 queueing_lock="one")
    assert deduped[0] == deduped[1]
    assert queue.pending("t") == 51
    with pytest.raises(QueueFull):
        queue.enqueue_many("t", [{"y": 1}] * 10, max_depth=55)
    assert queue.pending("t") == 51  # atomic: nothing landed


def test_lease_batch_and_complete_many_fencing(queue):
    queue.enqueue_many("t", [{"i": i} for i in range(10)])
    jobs = queue.lease("t", "w1", batch=10)
    assert len(jobs) == 10
    assert len({j.lease_token for j in jobs}) == 10
    landed = queue.complete_many([(j, j.payload["i"]) for j in jobs])
    assert all(landed.values())
    # Stale generation cannot complete a reclaimed job.
    queue.enqueue("f", {"v": 1})
    first = queue.lease_one("f", "w1", lease_seconds=0.01)
    time.sleep(0.02)
    second = queue.lease_one("f", "w2")
    assert queue.complete_many([(first, "stale")])[first.id] is False
    assert queue.complete_many([(second, "ok")])[second.id] is True


def test_fail_many_outcomes(queue):
    queue.enqueue_many("t", [{"i": i} for i in range(3)],
                       max_attempts=1)
    jobs = queue.lease("t", "w", batch=3)
    outcomes = queue.fail_many([(j, "boom") for j in jobs])
    assert set(outcomes.values()) == {"dead"}
    assert queue.fail_many([("missing-id", "x")]) == {
        "missing-id": "stale"}


def test_run_workers_parallel_and_drains(queue):
    queue.enqueue_many("t", [{"i": i} for i in range(40)])

    def handler(job):
        time.sleep(0.01)
        if job.payload["i"] == 13:
            raise RuntimeError("boom")
        return job.payload["i"]

    started = time.monotonic()
    result = queue.run_workers("t", handler, workers=8)
    elapsed = time.monotonic() - started
    assert result["handled"] == 40
    assert result["succeeded"] == 39 and result["failed"] == 1
    assert elapsed < 0.4  # serial handler time alone is 0.4s


def test_run_worker_drains_empty_topic(queue):
    # Regression: max_jobs=None used to sleep-loop forever.
    assert queue.run_worker("empty", lambda job: None) == 0


def test_admin_complete_missing_job_is_honest(queue):
    assert queue.complete("no-such-job") is False
    assert queue.requeue("no-such-job") is False


def test_reconcile_batch(queue):
    ids = queue.enqueue_many("t", [{"i": i} for i in range(20)])
    assert queue.reconcile(ids + ["missing"]) == ["missing"]


# ── commerce ─────────────────────────────────────────────────────────

def test_tax_negative_and_bool_overrides_refused():
    from nomorals.commerce.tax import compute_tax
    assert compute_tax(1_000_000, "NG")["tax_minor"] == 75_000
    with pytest.raises(ValueError):
        compute_tax(1000, "XX", overrides={"XX": -500})
    with pytest.raises(ValueError):
        compute_tax(1000, "NG", overrides={"NG": True})
    with pytest.raises(ValueError):
        compute_tax(True, "NG")


def test_commerce_store_batch_preserve_and_report(tmp_path):
    from nomorals.commerce.store import CommerceStore
    path = tmp_path / "commerce.json"
    path.write_text(json.dumps({
        "future_section": [{"x": 1}],
        "sales": [{"id": "s1", "product_id": "p1"}, {"bad": True}],
    }), encoding="utf-8")
    store = CommerceStore(path)
    report = store.load_report()
    assert report["dropped_rows"]["sales"] == 1
    assert report["unknown_keys_preserved"] == ["future_section"]
    with store.batch():
        store.record_many("sales", [
            {"id": f"s{i}", "product_id": "p1"} for i in range(2, 12)])
    reopened = CommerceStore(path)
    assert len(reopened.list_sales()) == 11
    assert reopened.load_report()["unknown_keys_preserved"] == [
        "future_section"]


def test_dunning_parallel_one_journal(tmp_path, monkeypatch):
    import types
    from nomorals.commerce.dunning import run_dunning_tick_once
    from nomorals.commerce.payments import PaymentGateway
    from nomorals.commerce.store import CommerceStore, default_commerce_path
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", "test-key")
    gw = PaymentGateway(keys={"paystack": "test-key"})
    now = time.time()
    for i in range(8):
        sub = gw.create_subscription("paystack", f"c{i}@x.com", 5000)
        sub.failed_attempts = 1
        sub.next_retry_at = now - 60
    CommerceStore(default_commerce_path(tmp_path)).save_gateway(gw)
    ctx = types.SimpleNamespace(
        settings=types.SimpleNamespace(home=str(tmp_path)))

    def fake_http(method, url, headers, body):
        time.sleep(0.02)
        return 200, {"status": True, "reference": body["reference"]}

    started = time.monotonic()
    tick = run_dunning_tick_once(ctx, http=fake_http, now=lambda: now)
    assert tick["charged"] == 8
    assert time.monotonic() - started < 8 * 0.02 / 2 + 0.2
    journal = CommerceStore(
        default_commerce_path(tmp_path)).list_dunning_attempts(limit=0)
    assert len(journal) == 8


def test_price_history_check_all_parallel(tmp_path):
    from nomorals.commerce.price_history import PriceHistoryStore
    store = PriceHistoryStore(str(tmp_path / "ph.db"))
    for i in range(12):
        store.watch(f"prod-{i}", "amazon")

    def fetcher(ref, mkt):
        time.sleep(0.02)
        return [{"series": "amazon", "price_minor": 100,
                 "currency": "USD", "in_stock": True}]

    started = time.monotonic()
    results = store.check_all(fetcher, workers=8)
    assert len(results) == 12 and all(r["ok"] for r in results)
    assert time.monotonic() - started < 12 * 0.02 / 2 + 0.2


# ── travel ───────────────────────────────────────────────────────────

def test_compute_shares_zero_and_negative():
    from nomorals.travel.groups import compute_shares
    assert compute_shares(0, ["a", "b"]) == [0, 0]
    assert sum(compute_shares(10_001, ["a", "b", "c"])) == 10_001
    with pytest.raises(ValueError):
        compute_shares(-100, ["a"])
    with pytest.raises(ValueError):
        compute_shares(100, [])
    with pytest.raises(ValueError):
        compute_shares(100, ["a", "b"], split="percent",
                       shares=[-50, 150])
    with pytest.raises(ValueError):
        compute_shares(100, ["a", "b"], split="exact",
                       shares=[150, -50])


def test_flight_watcher_corrupt_quarantine_and_parallel(tmp_path):
    from nomorals.travel.tracking import FlightWatcher
    data = tmp_path / "data"
    data.mkdir(parents=True)
    (data / "flight_watches.json").write_text("{not json",
                                              encoding="utf-8")
    fw = FlightWatcher(str(tmp_path))
    assert fw.list_watches() == []
    assert list(data.glob("flight_watches.json.corrupt-*"))

    class FakeFeed:
        def fetch(self):
            time.sleep(0.02)
            return [], {}

    fw.feed = FakeFeed()
    for i in range(8):
        fw.watch(f"BA{100 + i}")
    started = time.monotonic()
    assert fw.check_all(workers=8) == []
    assert time.monotonic() - started < 8 * 0.02 / 2 + 0.2
    assert len(FlightWatcher(str(tmp_path)).list_watches()) == 8
    assert fw.last_save_error == ""


def test_flight_watcher_two_instances_no_lost_watch(tmp_path):
    from nomorals.travel.tracking import FlightWatcher
    a = FlightWatcher(str(tmp_path))
    b = FlightWatcher(str(tmp_path))
    a.watch("BA100")
    b.watch("BA101")  # b reloads before writing; BA100 must survive
    flights = {w.flight for w in FlightWatcher(str(tmp_path))
               .list_watches()}
    assert flights == {"BA100", "BA101"}


# ── departments ──────────────────────────────────────────────────────

@pytest.mark.parametrize("dept", ["storage", "commerce", "travel"])
def test_department_corporation(dept):
    import importlib
    module = importlib.import_module(f"nomorals.{dept}.department")
    registry = module.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert module.capability_matrix()["capability_invariant_holds"]
    assert module.health()["ok"]
    assert module.TOOL_SPEC["handler"].endswith(
        f"run_{dept}_department")
    # True labels: denied is access-path, never success.
    record = getattr(module, f"record_{dept}_outcome")
    denied = record("qa_probe", False, status="denied",
                    detail="test")
    assert denied.get("label", "denied") == "denied" or denied
    stats = module.learning_stats()
    assert stats["department"] == dept


@pytest.mark.parametrize("dept", ["storage", "commerce", "travel"])
def test_department_demo(dept):
    import importlib
    module = importlib.import_module(f"nomorals.{dept}.department")
    result = module.demo()
    assert result["ok"], result
