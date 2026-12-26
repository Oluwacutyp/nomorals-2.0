import os
import pytest
from nomorals.missions.query import format_missions_query, missions_is_write, missions_query

def test_status_absent_creates_nothing(tmp_path):
    root=str(tmp_path/"home")
    out=missions_query("status",root=root)
    assert out["ok"] and out["stats"]["total"]==0
    assert not os.path.exists(tmp_path/"home")
    page=missions_query("actions",root=root,limit=2,offset=1)
    assert page["total"]>2 and len(page["items"])==2
    assert "Missions actions" in format_missions_query(page)
    assert missions_is_write("create") and not missions_is_write("list")
    assert missions_query("list",root=root)["total"]==0
    assert missions_query("templates",root=root)["total"]>=1
    assert not os.path.exists(tmp_path/"home")

def test_create_list_show_pause(tmp_path):
    root=str(tmp_path)
    out=missions_query("create",root=root,goal="Research the thing",tags=["research"],priority=3)
    assert out["ok"],out
    mid=out["mission"]["id"]
    assert missions_query("list",root=root)["total"]==1
    assert missions_query("list",root=root,status_filter="pending")["total"]==1
    assert missions_query("list",root=root,status_filter="done")["total"]==0
    shown=missions_query("show",root=root,mission_id=mid)
    assert shown["mission"]["goal"]=="Research the thing"
    assert missions_query("search",root=root,text="research")["total"]==1
    paused=missions_query("pause",root=root,mission_id=mid,note="wait")
    assert paused["mission"]["status"]=="paused"
    assert missions_query("status",root=root)["stats"]["active"]==1

def test_template_child_checkpoint_stall(tmp_path):
    root=str(tmp_path)
    tpl=missions_query("templates",root=root)["items"][0]["key"]
    out=missions_query("create_template",root=root,template=tpl,goal="Templated goal")
    assert out["ok"],out
    mid=out["mission"]["id"]
    child=missions_query("spawn_child",root=root,mission_id=mid,goal="Child goal")
    assert child["ok"] and child["mission"]["parent_id"]==mid
    assert missions_query("children",root=root,mission_id=mid)["total"]==1
    assert missions_query("tree",root=root,mission_id=mid)["tree"]["children"]
    assert missions_query("checkpoint",root=root,mission_id=mid,label="mark")["ok"]
    assert missions_query("checkpoints",root=root,mission_id=mid)["total"]==1
    assert missions_query("stall",root=root,mission_id=mid,code="waiting_on_provider",note="on provider")["ok"]
    assert missions_query("clear_stall",root=root,mission_id=mid)["cleared"] is True

def test_garbage_named_no_echo_no_create(tmp_path):
    root=str(tmp_path/"home")
    for kw in ({"action":123},{"action":"list","limit":"2"},
               {"action":"list","limit":0},{"action":"list","limit":True},
               {"action":"list","status_filter":"secret-status"},
               {"action":"create","goal":123},{"action":"create","goal":"x","tags":"bare"},
               {"action":"create","goal":"x","tags":[123]},
               {"action":"create","goal":"x","priority":"false"},
               {"action":"create","goal":"x","priority":False},
               {"action":"create_template","goal":"x","template":"secret-tpl"},
               {"action":"status","bogus":1},{"action":"nope"}):
        out=missions_query(root=root,**kw)
        assert not out["ok"] and out["error_kind"]=="bad_input",kw
    assert "secret-status" not in str(missions_query("list",root=root,status_filter="secret-status"))
    assert missions_query("create",root=root)["error_kind"]=="bad_input"
    assert not os.path.exists(tmp_path/"home")

def test_not_found_no_id_echo(tmp_path):
    root=str(tmp_path)
    out=missions_query("show",root=root,mission_id="secret-missing-id")
    assert out["error_kind"]=="not_found" and "secret-missing-id" not in str(out)
    assert not os.path.exists(tmp_path/"data")

def test_corrupt_store_unavailable(tmp_path):
    d=tmp_path/"data";d.mkdir();f=d/"nomorals.db";f.write_bytes(b"not sqlite at all.....")
    out=missions_query("status",root=str(tmp_path))
    assert not out["ok"] and out["error_kind"]=="unavailable"
    assert f.read_bytes().startswith(b"not sqlite")

def test_symlink_refused_and_sibling_strictness(tmp_path):
    real=tmp_path/"real";real.mkdir();link=tmp_path/"link";link.symlink_to(real)
    out=missions_query("status",root=str(link))
    assert not out["ok"] and out["error_kind"]=="refused"
    from nomorals.core.errors import ValidationError
    from nomorals.missions import Mission
    from nomorals.missions.department import run_missions_department
    with pytest.raises(ValidationError):
        Mission(goal="x",tags="bare")
    with pytest.raises(ValidationError):
        Mission(goal="x",priority=True)
    with pytest.raises(ValidationError):
        Mission(goal=123)
    bad=run_missions_department("secret-action")
    assert not bad["ok"] and "secret-action" not in str(bad)
    assert not run_missions_department(123)["ok"]
