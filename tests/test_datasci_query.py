"""Wave 174: datasci parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.core.errors import ToolError
from nomorals.tools.datasci import (
    datasci_query, dispatch, format_datasci_query)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path / "ws")))


def _csv(tmp_path, name="sales.csv", rows=10):
    p = tmp_path / name
    lines = ["city,amount"] + [
        f"{'Lagos' if i % 2 else 'Accra'},{i * 10}"
        for i in range(rows)]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def test_catalogue_paged_nothing_created(tmp_path):
    ctx = _ctx(tmp_path)
    seen = []
    for offset in range(0, 25, 5):
        out = datasci_query("actions", context=ctx, limit=5,
                            offset=offset)
        assert out["ok"] and out["total"] == 25
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 25
    assert "load" in out["post_only"] and "head" not in out["post_only"]
    assert not (tmp_path / "ws").exists()  # catalogue creates nothing
    status = datasci_query("status", context=ctx)
    assert status["ok"] and status["ready"] and status["dataset_count"] == 0
    assert not (tmp_path / "ws").exists()
    assert "datasci status:" in format_datasci_query(status)
    fmt = datasci_query("formats", context=ctx, limit=4, offset=8)
    assert fmt["total"] == 10 and fmt["count"] == 2
    kinds = datasci_query("plot_kinds", context=ctx, limit=20)
    assert kinds["total"] == 11
    themes = datasci_query("themes", context=ctx, limit=2, offset=2)
    assert themes["total"] == 4 and themes["count"] == 2
    back = datasci_query("backends", context=ctx, limit=3, offset=3)
    assert back["total"] == 6 and back["count"] == 3
    assert not datasci_query("nope", context=ctx)["ok"]
    assert not datasci_query("actions", context=ctx, limit=True)["ok"]
    assert not datasci_query("actions", context=ctx, offset=-1)["ok"]


def test_load_list_head_counts_paged(tmp_path):
    ctx = _ctx(tmp_path)
    p = _csv(tmp_path)
    out = datasci_query("load", context=ctx, path=str(p), name="sales")
    assert out["ok"] and out["dataset"]["rows"] == 10
    assert len(out["dataset"]["sha256"]) == 64
    again = datasci_query("load", context=ctx, path=str(p), name="sales")
    assert not again["ok"] and again["error_kind"] == "refused"
    lst = datasci_query("list", context=ctx, limit=1)
    assert lst["ok"] and lst["total"] == 1
    head = datasci_query("head", context=ctx, name="sales",
                         limit=3, offset=3)
    assert head["ok"] and head["count"] == 3
    assert head["rows"][0]["amount"] == 30
    tail = datasci_query("tail", context=ctx, name="sales", limit=2)
    assert tail["rows"][-1]["amount"] == 90
    sample = datasci_query("sample", context=ctx, name="sales",
                           limit=4, seed=7)
    assert sample["ok"] and sample["count"] == 4
    assert sample["seed"] == 7
    counts = datasci_query("counts", context=ctx, name="sales",
                           column="city", limit=1, offset=1)
    assert counts["ok"] and counts["total"] == 2
    assert counts["count"] == 1 and not counts["has_more"]
    desc = datasci_query("describe", context=ctx, name="sales")
    assert desc["ok"] and desc["describe"]["rows"] == 10
    val = datasci_query("validate", context=ctx, name="sales")
    assert val["ok"] and "validate" in val
    missing = datasci_query("head", context=ctx, name="ghost")
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    assert "sales" in format_datasci_query(lst)


def test_query_sql_aggregate_clean_merge(tmp_path):
    ctx = _ctx(tmp_path)
    datasci_query("load", context=ctx, path=str(_csv(tmp_path)),
                  name="sales")
    q = datasci_query("query", context=ctx, name="sales",
                      expr="amount >= 50", limit=2, offset=2)
    assert q["ok"] and q["total"] == 5 and q["count"] == 2
    saved = datasci_query("query", context=ctx, name="sales",
                          expr="amount >= 50", as_name="big")
    assert saved["ok"] and saved["dataset"]["rows"] == 5
    sql = datasci_query(
        "sql", context=ctx, name="sales",
        statement="SELECT city, COUNT(*) AS n FROM dataset "
                  "GROUP BY city")
    assert sql["ok"] and sql["total"] == 2
    agg = datasci_query("aggregate", context=ctx, name="sales",
                        by="city", agg="amount:sum")
    assert agg["ok"] and agg["total"] == 2
    clean = datasci_query("clean", context=ctx, name="sales",
                          drop_duplicates=True, as_name="tidy")
    assert clean["ok"] and clean["dataset"]["rows"] == 10
    merged = datasci_query("merge", context=ctx, left="sales",
                           right="big", on="city,amount",
                           how="inner", as_name="joined")
    assert merged["ok"] and merged["dataset"]["rows"] == 5
    cmp_out = datasci_query("compare", context=ctx, a="sales",
                            b="big")
    assert cmp_out["ok"] and "compare" in cmp_out
    bad = datasci_query("query", context=ctx, name="sales",
                        expr="nope > 1")
    assert not bad["ok"] and bad["error_kind"] == "bad_input"


def test_export_plot_rename_drop(tmp_path):
    ctx = _ctx(tmp_path)
    datasci_query("load", context=ctx, path=str(_csv(tmp_path)),
                  name="sales")
    out_path = tmp_path / "out.json"
    exp = datasci_query("export", context=ctx, name="sales",
                        path=str(out_path), format="json")
    assert exp["ok"] and out_path.is_file()
    plot = datasci_query("plot", context=ctx, name="sales",
                         kind="bar", x="city", y="amount")
    assert plot["ok"] and plot["bytes"] > 0
    assert Path(plot["path"]).is_file()
    assert "chart" in format_datasci_query(plot)
    ren = datasci_query("rename", context=ctx, old="sales",
                        new="revenue")
    assert ren["ok"] and ren["dataset"]["name"] == "revenue"
    drop = datasci_query("drop", context=ctx, name="revenue")
    assert drop["ok"] and drop["dropped"] == "revenue"
    gone = datasci_query("drop", context=ctx, name="revenue")
    assert not gone["ok"] and gone["error_kind"] == "not_found"


def test_validation_before_touch(tmp_path):
    ctx = _ctx(tmp_path)
    for kwargs in (
            {"action": "load", "path": "/x/data.txt"},
            {"action": "load"},
            {"action": "head"},
            {"action": "counts", "name": "s"},
            {"action": "merge", "left": "a", "right": "b",
             "on": "id", "as_name": "c", "how": "sideways"},
            {"action": "clean", "name": "s", "drop_na": "some"},
            {"action": "clean", "name": "s", "coerce": "amount"},
            {"action": "aggregate", "name": "s", "by": "city",
             "agg": "amount,sum"},
            {"action": "plot", "name": "s", "kind": "pie3d"},
            {"action": "plot", "name": "s", "kind": "bar",
             "theme": "neon"},
            {"action": "plot", "name": "s", "kind": "bar",
             "bins": 0},
            {"action": "export", "name": "s", "path": "/x/o.parquet",
             "format": "parquet"},
            {"action": "head", "name": "s", "n": -1},
            {"action": "counts", "name": "s", "column": "c",
             "n": True},
            {"action": "load", "path": "/x/d.csv",
             "overwrite": "yes"},
            {"action": "rename", "old": "a"}):
        out = datasci_query(context=ctx, **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs
    assert not (tmp_path / "ws").exists()


def test_dispatch_sibling_root_fixes(tmp_path):
    ctx = _ctx(tmp_path)
    p = _csv(tmp_path)
    # Garbage booleans used to read as False silently.
    with pytest.raises(ToolError):
        dispatch(ctx, action="load", path=str(p), name="s",
                 overwrite="maybe")
    assert dispatch(ctx, action="load", path=str(p),
                    name="s")["ok"]
    # Negative n used to slice from the wrong end / mean unlimited.
    for action, kw in (("head", {}), ("tail", {}), ("sample", {}),
                       ("counts", {"column": "city"})):
        out = dispatch(ctx, action=action, name="s", n="-2", **kw)
        assert not out["ok"], action
    out = dispatch(ctx, action="plot", name="s", kind="hist",
                   x="amount", bins="0")
    assert not out["ok"]
    out = dispatch(ctx, action="plot", name="s", kind="bar",
                   x="city", top_n="-1")
    assert not out["ok"]


def test_endpoint_get_reads_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_datasci(
        req("GET", {"action": "actions", "limit": "5",
                    "offset": "5"}))
    assert status == 200
    data = json.loads(payload)
    assert data["count"] == 5 and data["total"] == 25
    status, _, payload = ep.h_devon_datasci(
        req("GET", {"action": "status"}))
    assert status == 200 and json.loads(payload)["ready"]
    for action in ("load", "query", "sql", "plot", "drop"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_datasci(req("GET", {"action": action}))
        assert exc.value.status == 400
    p = _csv(tmp_path)
    status, _, payload = ep.h_devon_datasci(
        req("POST", body={"action": "load", "path": str(p),
                          "name": "sales"}))
    assert status == 200 and json.loads(payload)["dataset"]["rows"] == 10
    status, _, payload = ep.h_devon_datasci(
        req("GET", {"action": "head", "name": "sales",
                    "limit": "3", "offset": "3"}))
    assert status == 200
    assert json.loads(payload)["rows"][0]["amount"] == 30
    with pytest.raises(HttpError) as exc:
        ep.h_devon_datasci(req("GET", {"action": "head",
                                       "name": "ghost"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_datasci(
            req("POST", body={"action": "load", "path": str(p),
                              "name": "sales"}))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:
        ep.h_devon_datasci(
            req("POST", body={"action": "head", "name": "sales",
                              "limit": True}))
    assert exc.value.status == 400
