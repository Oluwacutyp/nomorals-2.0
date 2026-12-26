"""Wave 296: ta parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.ta.query import format_ta_query, ta_is_write, ta_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
CLOSES = [100.0, 101.0, 102.0, 103.0, 102.0, 104.0, 105.0]


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = ta_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = ta_query("actions", home=home, limit=2)
    assert actions["total"] == 26 and len(actions["items"]) == 2
    assert "TA actions" in format_ta_query(actions)
    specialists = ta_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = ta_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = ta_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 2
    assert owner_caps["caps_total"] == 2
    assert owner_caps["items"][0]["zero_means"] == "unlimited"
    assert ta_query("modules", home=home)["total"] >= 10
    assert "TA:" in format_ta_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert ta_is_write("outcome_record")
    assert ta_is_write("proof")
    assert not ta_is_write("rsi")
    assert not ta_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = ta_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = ta_query("rsi", home=home, closes=CLOSES)
    assert not unscoped_compute["ok"]
    store = ta_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = ta_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_over_caller_closes_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    sma = ta_query("sma", home=home, closes=[0, 2, 4], window=2,
                   **WHO)
    assert sma["ok"] and sma["sma"]["last"] == 3.0
    assert sma["sma"]["zero_close_honoured"] is True
    ema = ta_query("ema", home=home, closes=CLOSES, window=3, **WHO)
    assert ema["ok"] and ema["ema"]["count"] == len(CLOSES)
    rsi = ta_query("rsi", home=home, closes=CLOSES, period=14,
                   **WHO)
    assert rsi["ok"] and 0 <= rsi["rsi"]["last"] <= 100
    returns = ta_query("returns", home=home, closes=CLOSES, **WHO)
    assert returns["ok"]
    assert len(returns["returns"]["series"]) == len(CLOSES) - 1
    vol = ta_query("volatility", home=home, closes=CLOSES, **WHO)
    assert vol["ok"] and vol["volatility"]["annualised"] > 0
    assert vol["volatility"]["periods_per_year"] == 252
    dumped = json.dumps(rsi)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = ta_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert ta_query("health", home=home, **WHO)["health"]["ok"]
    assert ta_query("doctor", home=home, **WHO)["ok"]
    qa = ta_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = ta_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = ta_query("outcome_record", home=home, name="rsi",
                    success=False, detail="boom", latency_ms=0,
                    **WHO)
    assert made["ok"] and made["recorded"]
    learning = ta_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = ta_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = ta_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("rsi", {"closes": "100,101,102"}),
        ("rsi", {"closes": [100, "false", 102]}),
        ("rsi", {"closes": [100, True, 102]}),
        ("rsi", {"closes": CLOSES, "period": 0}),
        ("rsi", {"closes": CLOSES, "period": "false"}),
        ("sma", {"closes": CLOSES, "window": 0}),
        ("sma", {}),
        ("returns", {"closes": [100, 0, 102]}),
        ("volatility", {"closes": [100, 101]}),
        ("rsi", {"closes": CLOSES, "values": CLOSES}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = ta_query(action, **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not ta_query(123, home=home)["ok"]
    assert not ta_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    import pandas as pd

    from nomorals.ta import indicators, math as ta_math
    from nomorals.ta.department import (
        record_ta_outcome, run_ta_department, speed_proof,
        ta_sizing)
    series = pd.Series(CLOSES)
    assert ta_math.sma(series, 1).iloc[-1] == CLOSES[-1]
    assert ta_math.ema(series, 1).iloc[-1] == CLOSES[-1]
    for bad in (0, -1, True, "false", None):
        with pytest.raises(ValueError):
            ta_math.sma(series, bad)
        with pytest.raises(ValueError):
            ta_math.ema(series, bad)
        with pytest.raises(ValueError):
            ta_math.rsi(series, bad)
    with pytest.raises(ValueError):
        ta_math.ensure_ohlcv("bare-string")
    with pytest.raises(ValueError):
        ta_math.log_returns("bare-string")
    frame = pd.DataFrame({
        "open": CLOSES, "high": CLOSES, "low": CLOSES,
        "close": CLOSES, "volume": [1] * len(CLOSES)})
    with pytest.raises(ValueError):
        indicators.rsi(frame, period=0)
    with pytest.raises(ValueError):
        indicators.macd(frame, fast="false")
    with pytest.raises(ValueError):
        indicators.bollinger(frame, period=True)
    with pytest.raises(ValueError):
        indicators.wma(series, 0)
    with pytest.raises(ValueError):
        record_ta_outcome("rsi", "false")
    with pytest.raises(ValueError):
        ta_sizing(123)
    with pytest.raises(ValueError):
        speed_proof(symbols=0)
    assert run_ta_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    snapshot = home / "ta_department" / "snapshot.json"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text("not json at all", encoding="utf-8")
    store = ta_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    assert store["store"]["snapshot_present"] is True
    write = ta_query("outcome_record", home=str(home), name="x",
                     success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert snapshot.read_text(encoding="utf-8") == "not json at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = ta_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                              monkeypatch,
                                              capsys):
    home = str(tmp_path / "home")
    plain = ta_query("command", home=home,
                     text="ta specialists indicators", **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = ta_query("dispatch", home=home, text="specialists",
                          **WHO)
    assert dispatched["ok"]
    from nomorals.ta.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "TA actions" in capsys.readouterr().out
    assert _main(["rsi", "100,101,102,103,102,104",
                  "--period", "14", "--home", home,
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert 0 <= payload["rsi"]["last"] <= 100
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.tools.ta_department import register

    class _Registry:
        def __init__(self):
            self.fns = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool = registry.fns["ta_department"]
    tool_out = tool("rsi", closes=CLOSES, period=14, home=home)
    assert tool_out["ok"]
    assert 0 <= tool_out["rsi"]["last"] <= 100
    legacy_tool = tool("metrics")
    assert "actions" in legacy_tool
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/ta", "devon_ta") in EP_ROUTES
    assert ("POST", "/v1/devon/ta", "devon_ta") in EP_ROUTES
    assert "GET /v1/devon/ta" in ROUTE_DOCS
    assert "POST /v1/devon/ta" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_ta(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_ta(req("GET", query={"action": "rsi"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_ta(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_ta(req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_ta(req(
        "POST", body={"action": "rsi", "closes": CLOSES,
                      "period": 14, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert 0 <= payload["rsi"]["last"] <= 100
    assert "tenant-secret" not in raw.decode()
