"""Wave 13B: assets + meta + hub departments to god-tier.

Real gaps fixed and proven here:
- assets: Reminder.due_date was the last-service date; corrupt ledger
  read empty then overwritten (no backup/quarantine/load_errors);
  silent save failures; fixed tmp-name writer collisions; no lock;
  backdated service regressed last-service; never-serviced assets
  never due; total_cost currency silently ignored; NaN/bool accepted;
  no update/retire/search/history/summary/forecast/integrity/batch;
  surface-thin (no tool/API dispatch, CLI proof-only); denied counted
  as local failure.
- meta: serial scan (no lanes); cache save crashed on
  with_suffix('.json.tmp'); duplicate module names silently
  overwritten; AnnAssign __all__ missed; reversed __main__ guard
  missed; orphan census rows for removed mesh/hub entries; no
  catalogue-vs-scan reconciliation, snapshots/drift, department,
  learning, CLI, standalone proof.
- hub: max_wait=0 (owner-uncapped) silently disabled every long-poll
  via min(wait, 0); NaN/inf/bool/string-capabilities coercions;
  rate-limiter bucket map grew unbounded on the allowed path;
  metrics label cardinality unbounded + unescaped; no latency
  metrics; broken-pipe skipped metrics; TLS start leaked socket;
  receipt chain forked under concurrency; verify_chain truncation
  masqueraded as full verification; OpenAPI path-level params/$ref
  dropped, duplicate operation names collided, unbounded responses;
  no department/learning/standalone proof.

Isolated: tmp stores/trees, loopback port 0 only, no credentials.
"""

from __future__ import annotations

import json
import math
import threading
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pytest

import nomorals.assets.department
import nomorals.assets.maintenance
import nomorals.assets.surface
import nomorals.hub.control
import nomorals.hub.department
import nomorals.hub.server
import nomorals.meta.department
import nomorals.meta.dormant_inventory
import nomorals.meta.expose_dormant
from nomorals.assets import Asset, AssetLedger, ServiceRecord, register_kind
from nomorals.assets.surface import dispatch as assets_dispatch
from nomorals.hub.control import ControlPlane, openapi_to_mcp
from nomorals.hub.server import HubServer, hub_config, serve
from nomorals.meta.department import (
    diff_snapshots,
    reconcile,
    snapshot,
)
from nomorals.meta.department import (
    dispatch as meta_dispatch,
)
from nomorals.meta.dormant_inventory import clear_cache, scan
from nomorals.storage.db import Database

# ---------------------------------------------------------------- assets

def test_due_date_is_actual_due_date_and_never_serviced_schedules():
    ledger = AssetLedger()
    car = ledger.add_asset(Asset(
        name="Camry", kind="vehicle", interval_days=90,
        last_service_date=date(2026, 1, 1)))
    gen = ledger.add_asset(Asset(
        name="Gen", kind="generator", interval_days=30,
        purchase_date=date(2026, 1, 1)))  # never serviced
    due = {r.asset_id: r for r in ledger.due_reminders(date(2026, 4, 15))}
    assert due[car.id].due_date == date(2026, 4, 1)  # not 2026-01-01
    assert due[car.id].days_overdue == 14
    assert gen.id in due and due[gen.id].overdue


def test_backdated_service_never_regresses_schedule():
    ledger = AssetLedger()
    car = ledger.add_asset(Asset(name="Camry", kind="vehicle",
                                 interval_days=90, odometer_km=20000))
    ledger.log_service(ServiceRecord(
        asset_id=car.id, service_date=date(2026, 3, 1),
        description="major", cost_minor=100, odometer_km=20000))
    ledger.log_service(ServiceRecord(
        asset_id=car.id, service_date=date(2026, 1, 1),
        description="historical", cost_minor=50, odometer_km=15000))
    asset = ledger.get_asset(car.id)
    assert asset.last_service_date == date(2026, 3, 1)
    assert asset.last_service_km == 20000
    assert ledger.total_cost(car.id) == 150


def test_validation_nan_bool_currency_and_adjustment():
    with pytest.raises(ValueError):
        Asset(name="X", odometer_km=math.nan)
    with pytest.raises(ValueError):
        Asset(name="X", interval_km=math.inf)
    with pytest.raises(ValueError):
        ServiceRecord(asset_id="a", service_date=date(2026, 1, 1),
                      description="x", cost_minor=True)
    with pytest.raises(ValueError):  # accidental negative still refused
        ServiceRecord(asset_id="a", service_date=date(2026, 1, 1),
                      description="x", cost_minor=-5)
    adj = ServiceRecord(asset_id="a", service_date=date(2026, 1, 1),
                        description="correction", cost_minor=-5,
                        adjustment=True)
    assert adj.cost_minor == -5
    ledger = AssetLedger()
    car = ledger.add_asset(Asset(name="Camry", kind="vehicle"))
    with pytest.raises(ValueError, match="not '€'"):
        ledger.total_cost(car.id, currency="€")
    assert AssetLedger.format_cost(-1250, "₦") == "-₦12.50"


def test_owner_registered_kind_and_retire_search_forecast_summary():
    register_kind("boat")
    ledger = AssetLedger()
    boat = ledger.add_asset(Asset(
        name="Boat", kind="boat", interval_km=1000, interval_days=60,
        odometer_km=900, last_service_km=0,
        last_service_date=date(2026, 1, 1),
        metadata={"serial": "B-1"}))
    assert ledger.list_assets(search="b-1")[0].id == boat.id
    fc = ledger.forecast(boat.id, as_of=date(2026, 2, 1), km_per_day=10)
    assert fc["due_km"] == 1000 and fc["km_remaining"] == 100
    assert fc["projected_km_due_date"] == "2026-02-11"
    ledger.log_service(ServiceRecord(
        asset_id=boat.id, service_date=date(2026, 2, 1),
        description="hull", cost_minor=500, vendor="Dock"))
    summary = ledger.summary()
    assert summary["by_kind"]["boat"]["cost_minor"] == 500
    assert summary["by_vendor"]["Dock"] == 500
    ledger.retire_asset(boat.id)
    assert ledger.due_reminders(date(2027, 1, 1)) == []
    assert len(ledger.due_reminders(date(2027, 1, 1),
                                    include_retired=True)) == 1
    assert ledger.history(boat.id, vendor="dock")


def test_corrupt_ledger_recovers_backup_and_quarantines(tmp_path):
    path = tmp_path / "assets.json"
    ledger = AssetLedger(str(path))
    car = ledger.add_asset(Asset(name="Camry", kind="vehicle"))
    ledger.add_asset(Asset(name="Gen", kind="generator"))  # .bak = 1 asset
    assert (tmp_path / "assets.json.bak").exists()
    path.write_text("{corrupt", encoding="utf-8")
    recovered = AssetLedger(str(path))
    assert recovered.recovered_from_backup
    assert list(recovered.assets) == [car.id]
    assert recovered.load_errors  # honest, not silent
    recovered.add_asset(Asset(name="AC", kind="ac"))
    assert list(tmp_path.glob("assets.json.corrupt-*"))  # quarantined
    assert AssetLedger(str(path)).summary()["assets"] == 2


def test_load_errors_duplicates_orphans_and_integrity(tmp_path):
    path = tmp_path / "assets.json"
    good = Asset(name="Gen", kind="generator")
    path.write_text(json.dumps({
        "assets": [good.to_dict(), good.to_dict(), {"name": 3}],
        "records": [
            {"id": "r1", "asset_id": "ghost",
             "service_date": "2026-01-01", "description": "x",
             "cost_minor": 7},
            {"id": "r1", "asset_id": good.id,
             "service_date": "2026-01-02", "description": "dup",
             "cost_minor": 1},
        ]}), encoding="utf-8")
    ledger = AssetLedger(str(path))
    assert len(ledger.assets) == 1
    assert len(ledger.orphaned_records) == 1  # retained, not dropped
    assert any("duplicate" in e for e in ledger.load_errors)
    assert not ledger.integrity()["ok"]


def test_batch_single_save_and_concurrent_writers(tmp_path):
    path = str(tmp_path / "assets.json")
    ledger = AssetLedger(path)
    assets = [Asset(name=f"a-{i}", kind="other") for i in range(50)]
    started = time.perf_counter()
    ledger.add_assets(assets)
    assert time.perf_counter() - started < 2.0
    assert len(AssetLedger(path).assets) == 50

    def writer(n):
        for i in range(10):
            ledger.log_service(ServiceRecord(
                asset_id=assets[n].id, service_date=date(2026, 1, 1),
                description=f"s{i}", cost_minor=1))

    threads = [threading.Thread(target=writer, args=(n,))
               for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(AssetLedger(path).records) == 80


def test_assets_surface_dispatch_full_domain(tmp_path):
    path = str(tmp_path / "assets.json")
    added = assets_dispatch("add", path=path, name="Camry",
                            kind="vehicle", interval_days=90)
    assert added["ok"], added
    asset_id = added["asset"]["id"]
    svc = assets_dispatch("service", path=path, asset_id=asset_id[:6],
                          description="oil", cost_minor=4500000,
                          service_date="2026-01-01")
    assert svc["ok"] and svc["total_cost_minor"] == 4500000
    for action in ("list", "due", "costs", "summary", "integrity",
                   "export", "health", "metrics", "learning"):
        assert assets_dispatch(action, path=path)["ok"], action
    unknown = assets_dispatch("frobnicate", path=path)
    assert not unknown["ok"] and "list" in unknown["actions"]
    # denied teaches as access-path locally, never as failure
    m = nomorals.assets.department.metrics()
    assert m["denied"] >= 1
    # tool registration pattern
    registered = {}

    class FakeRegistry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = (kw, fn)
                return fn
            return deco

    nomorals.assets.surface.register(FakeRegistry())
    assert "assets" in registered
    assert registered["assets"][1](action="health")["ok"]


def test_assets_department_proof_and_cli(tmp_path, capsys):
    proof = nomorals.assets.department.self_proof()
    assert proof["ok"] and proof["elapsed_s"] < 5
    path = str(tmp_path / "assets.json")
    assert nomorals.assets.department.main(
        ["list", "--path", path]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]


# ------------------------------------------------------------------ meta

def _tree(root: Path) -> Path:
    pkg = root / "nomorals"
    (pkg / "engines").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "engines" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "engines" / "used.py").write_text(
        "__all__: list[str] = ['run']\n\ndef run():\n    return 1\n",
        encoding="utf-8")
    (pkg / "engines" / "orphan.py").write_text(
        "def run():\n    return 2\n", encoding="utf-8")
    (pkg / "engines" / "dup.py").write_text("X = 1\n", encoding="utf-8")
    (pkg / "engines" / "dup").mkdir()
    (pkg / "engines" / "dup" / "__init__.py").write_text(
        "X = 2\n", encoding="utf-8")
    (pkg / "main_mod.py").write_text(
        "from nomorals.engines import used\n\n"
        "if '__main__' == __name__:\n    used.run()\n", encoding="utf-8")
    return root


def test_meta_scan_parallel_identical_and_duplicate_reported(tmp_path):
    clear_cache()
    root = _tree(tmp_path)
    serial = scan(root, workers=1)
    parallel = scan(root, workers=8)
    assert {d.module for d in serial.dormant} == \
        {d.module for d in parallel.dormant}
    assert "nomorals.engines.orphan" in {d.module for d in serial.dormant}
    assert "nomorals.engines.used" not in {d.module for d in serial.dormant}
    assert serial.duplicate_modules == ["nomorals.engines.dup"]
    assert "nomorals.main_mod" in serial.entry_roots  # reversed guard
    used = [d for d in serial.dormant if d.module.endswith("used")]
    assert used == []
    assert parallel.workers_used == 7  # capped by file count


def test_meta_cache_file_roundtrip(tmp_path):
    clear_cache()
    root = _tree(tmp_path / "repo")
    cache = tmp_path / "cache.json"
    first = scan(root, cache_file=cache, workers=2)
    assert cache.exists()  # with_suffix('.json.tmp') used to crash here
    clear_cache()
    second = scan(root, cache_file=cache, workers=2)
    assert {d.module for d in first.dormant} == \
        {d.module for d in second.dormant}


def test_meta_reconcile_and_snapshot_diff(tmp_path):
    clear_cache()
    root = _tree(tmp_path / "repo")
    result = scan(root, workers=2)
    from types import SimpleNamespace

    catalogue = [
        SimpleNamespace(name="used organ", module="nomorals.engines.used",
                        status="wired", evidence="main_mod"),
        SimpleNamespace(name="orphan organ",
                        module="nomorals.engines.orphan",
                        status="wired", evidence="claimed"),
        SimpleNamespace(name="used dormant claim",
                        module="nomorals.engines.used",
                        status="dormant", evidence="stale"),
    ]
    out = reconcile(scan_result=result, catalogue=catalogue)
    assert [r["name"] for r in out["wired_but_dormant"]] == ["orphan organ"]
    assert [r["name"] for r in out["dormant_but_referenced"]] == \
        ["used dormant claim"]
    assert not out["ok"]
    snap_path = tmp_path / "snap.json"
    snapshot(root, path=snap_path, scan_result=result)
    snapshot(root, path=snap_path, scan_result=result)
    old = json.loads((tmp_path / "snap.json.prev").read_text())
    new = json.loads(snap_path.read_text())
    drift = diff_snapshots(old, new)
    assert drift["newly_dormant"] == [] and drift["newly_wired"] == []


def test_meta_catalogue_verify_no_orphan_rows():
    ok, problems = nomorals.meta.expose_dormant.verify_all(workers=4)
    assert problems == [] and len(ok) == 45  # census is 45/41/2/2
    assert meta_dispatch("catalogue", status="dormant")["count"] == 2
    assert not meta_dispatch("nope")["ok"]
    assert meta_dispatch("health")["ok"]


def test_meta_department_proof():
    proof = nomorals.meta.department.self_proof()
    assert proof["ok"] and proof["elapsed_s"] < 10


# ------------------------------------------------------------------- hub

@pytest.fixture()
def hub(tmp_path):
    db = Database(str(tmp_path / "hub.db"))
    db.migrate()
    server = serve(db, host="127.0.0.1", port=0, token="t0ken",
                   background=True)
    yield server, db
    server.stop()
    db.close()


def _call(hub, method, path, body=None, token="t0ken"):
    req = urllib.request.Request(
        hub.url + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method, headers={"Content-Type": "application/json",
                                "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def test_hub_uncapped_wait_is_not_zero_wait(tmp_path):
    db = Database(str(tmp_path / "hub.db"))
    db.migrate()
    server = HubServer(db, host="127.0.0.1", port=0, max_wait=0)
    assert server._cap_wait(30.0) == 30.0  # was min(30, 0) == 0
    capped = HubServer(db, host="127.0.0.1", port=0, max_wait=5)
    assert capped._cap_wait(30.0) == 5.0
    db.close()


def test_hub_config_env_junk_never_crashes(monkeypatch):
    monkeypatch.setenv("NM_HUB_MAX_WAIT_SECONDS", "banana")
    monkeypatch.setenv("NM_HUB_MAX_BODY_BYTES", "lots")
    config = hub_config()
    assert config["max_wait_seconds"] == 60.0
    assert config["max_body_bytes"] > 0


def test_hub_bad_coercions_are_400(hub):
    server, _db = hub
    # string capabilities must not iterate into single-char capabilities
    status, raw = _call(server, "POST", "/mesh/register",
                        {"name": "n", "capabilities": "gpu"})
    assert status == 400 and b"list of strings" in raw
    status, _ = _call(server, "POST", "/mesh/poll",
                      {"node_id": "x", "wait": "nan"})
    assert status == 400
    status, _ = _call(server, "GET", "/sync/pull?since_seq=0&timeout=inf")
    assert status == 400
    status, _ = _call(server, "POST", "/mesh/dispatch",
                      {"task_type": "t", "origin_node": "o",
                       "delay": True})
    assert status == 400


def test_hub_metrics_bounded_labels_and_latency(hub):
    server, _db = hub
    _call(server, "GET", "/health", token="")
    _call(server, "GET", "/scan-xyzzy-12345")
    _call(server, "GET", "/scan-other-67890")
    status, raw = _call(server, "GET", "/metrics")
    text = raw.decode()
    assert status == 200
    assert 'route="/other"' in text
    assert "scan-xyzzy" not in text  # cardinality bounded
    assert "nomorals_hub_request_latency_ms_mean" in text
    # HEAD works and carries no body
    req = urllib.request.Request(server.url + "/health", method="HEAD")
    with urllib.request.urlopen(req, timeout=10) as resp:
        assert resp.status == 200 and resp.read() == b""


def test_hub_learning_labels(hub):
    server, _db = hub
    _call(server, "GET", "/mesh/stats", token="wrong")  # 401 -> denied
    m = nomorals.hub.department.metrics()
    assert m["denied"] >= 1
    node = json.loads(_call(server, "POST", "/mesh/register",
                            {"name": "n1"})[1])["node"]
    _call(server, "POST", "/mesh/dispatch",
          {"task_type": "t", "origin_node": node["node_id"],
           "payload": {}})
    m = nomorals.hub.department.metrics()
    assert m["actions"]["route:/mesh/dispatch"]["success"] >= 1


def test_receipt_chain_concurrent_and_truncation_honest(tmp_path):
    db = Database(str(tmp_path / "control.db"))
    db.migrate()
    plane = ControlPlane(db=db)

    def writer(n):
        for i in range(15):
            plane._record(actor=f"w{n}", action="probe",
                          target=f"t{n}-{i}", args={}, result="ok")

    threads = [threading.Thread(target=writer, args=(n,))
               for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    full = plane.verify_chain(limit=0)
    assert full["ok"] and full["checked"] == 90 and not full["truncated"]
    partial = plane.verify_chain(limit=10)
    assert partial["truncated"] and partial["total"] == 90
    assert plane.list_receipts(limit=0) == []
    with pytest.raises(Exception):
        plane.list_receipts(limit=-1)  # SQL LIMIT -1 meant "all"
    db.close()


def test_openapi_path_params_refs_and_unique_names():
    doc = {
        "openapi": "3.0.3", "info": {"title": "T", "version": "1"},
        "servers": [{"url": "http://127.0.0.1:9"}],
        "components": {"parameters": {
            "Trace": {"name": "x-trace", "in": "header",
                      "schema": {"type": "string"}}}},
        "paths": {
            "/a/{item_id}": {
                "parameters": [{"name": "item_id", "in": "path",
                                "schema": {"type": "string"}},
                               {"$ref": "#/components/parameters/Trace"}],
                "get": {"operationId": "getThing",
                        "responses": {"200": {"description": "ok"}}},
                "post": {"operationId": "getThing",
                         "responses": {"200": {"description": "ok"}}},
            },
            "/b": {
                "get": {"operationId": "getThing",
                        "responses": {"200": {"description": "ok"}}},
            },
        },
    }
    defs, operations = openapi_to_mcp(doc)
    assert len(operations) == 3  # no name collision loss
    first = defs[0]["inputSchema"]
    assert "item_id" in first["required"]  # path param, always required
    assert "x-trace" in first["properties"]  # $ref resolved


def test_hub_department_proof_and_dispatch():
    proof = nomorals.hub.department.self_proof()
    assert proof["ok"] and proof["elapsed_s"] < 15
    assert nomorals.hub.department.dispatch("config")["ok"]
    assert nomorals.hub.department.dispatch("routes")["count"] > 20
    assert not nomorals.hub.department.dispatch("nope")["ok"]
