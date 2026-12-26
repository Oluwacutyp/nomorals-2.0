import os
from nomorals.assets.query import assets_is_write, assets_query, format_assets_query
from nomorals.assets.surface import dispatch

def test_status_absent_creates_nothing(tmp_path):
    root=str(tmp_path/"home")
    out=assets_query("status",root=root)
    assert out["ok"] and out["summary"]["assets"]==0
    assert not os.path.exists(tmp_path/"home")
    page=assets_query("actions",root=root,limit=2,offset=1)
    assert page["total"]>2 and len(page["items"])==2 and page["has_more"]
    assert "Assets actions" in format_assets_query(page)
    assert assets_is_write("add") and not assets_is_write("list")

def test_add_service_list_due_costs(tmp_path):
    root=str(tmp_path)
    out=assets_query("add",root=root,name="Camry",kind="vehicle",interval_days=180)
    assert out["ok"],out
    aid=out["asset"]["id"]
    svc=assets_query("service",root=root,asset_id=aid,description="oil",cost_minor=5000,service_date="2026-01-01")
    assert svc["ok"] and svc["total_cost_minor"]==5000
    lst=assets_query("list",root=root)
    assert lst["total"]==1 and lst["items"][0]["name"]=="Camry"
    assert assets_query("costs",root=root,asset_id=aid)["total_cost_minor"]==5000
    assert assets_query("history",root=root,asset_id=aid)["total"]==1

def test_garbage_types_named(tmp_path):
    root=str(tmp_path)
    for kw in ({"action":123},{"action":"list","limit":"2"},{"action":"list","limit":0},
               {"action":"due","include_retired":"false"},{"action":"add","name":123},
               {"action":"service","asset_id":"x","description":"y","cost_minor":1.5},
               {"action":"list","bogus":1},{"action":"nope"}):
        out=assets_query(root=root,**kw)
        assert not out["ok"] and out["error_kind"]=="bad_input",kw
    assert assets_query("add",root=root)["error_kind"]=="bad_input"
    assert assets_query("show",root=root,asset_id="missing-secret-ref")["error_kind"]=="not_found"
    assert "missing-secret-ref" not in str(assets_query("show",root=root,asset_id="missing-secret-ref"))

def test_surface_bool_false_not_laundered(tmp_path):
    path=str(tmp_path/"data"/"assets.json")
    out=dispatch("add",path=path,name="Gen",kind="generator")
    assert out["ok"]
    bad=dispatch("retire",path=path,asset_id=out["asset"]["id"],retired="false")
    assert not bad["ok"]
    still=dispatch("show",path=path,asset_id=out["asset"]["id"])
    assert still["asset"]["status"]=="active"

def test_corrupt_ledger_unavailable_not_emptied(tmp_path):
    p=tmp_path/"data";p.mkdir();f=p/"assets.json";f.write_text("{broken")
    out=assets_query("status",root=str(tmp_path))
    assert not out["ok"] and out["error_kind"]=="unavailable"
    assert f.read_text()=="{broken"

def test_symlink_refused(tmp_path):
    real=tmp_path/"real";real.mkdir();link=tmp_path/"link";link.symlink_to(real)
    out=assets_query("status",root=str(link))
    assert not out["ok"] and out["error_kind"]=="refused"

def test_kinds_and_register(tmp_path):
    root=str(tmp_path)
    assert assets_query("kinds",root=root)["total"]>=6
    assert assets_query("register_kind",root=root,kind="solar")["ok"]
    assert assets_query("add",root=root,name="Panel",kind="solar")["ok"]
