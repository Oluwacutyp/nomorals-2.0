import os
from nomorals.matching.query import format_matching_query, matching_is_write, matching_query

def test_status_absent_creates_nothing(tmp_path):
    root=str(tmp_path/"home")
    out=matching_query("status",root=root)
    assert out["ok"] and out["candidates"]==0
    assert not os.path.exists(tmp_path/"home")
    page=matching_query("actions",root=root,limit=2,offset=1)
    assert page["total"]>2 and len(page["items"])==2
    assert "Matching actions" in format_matching_query(page)
    assert matching_is_write("add") and not matching_is_write("daily")
    assert matching_query("daily",root=root)["ok"]
    assert not os.path.exists(tmp_path/"home")

def test_add_daily_candidates_like(tmp_path):
    root=str(tmp_path)
    out=matching_query("add",root=root,text="c1 | Python gig | python,remote | quality=0.9")
    assert out["ok"],out
    cands=matching_query("candidates",root=root)
    assert cands["total"]==1 and cands["items"][0]["candidate_id"]=="c1"
    daily=matching_query("daily",root=root,n=5)
    assert daily["ok"] and "Python gig" in daily["reply"]
    assert matching_query("like",root=root,text="c1")["ok"]
    assert matching_query("status",root=root)["candidates"]==1

def test_garbage_named(tmp_path):
    root=str(tmp_path)
    for kw in ({"action":123},{"action":"candidates","limit":"2"},
               {"action":"candidates","limit":0},{"action":"daily","n":0},
               {"action":"status","surface":"secret-surface"},
               {"action":"add","text":123},{"action":"status","bogus":1},
               {"action":"nope"}):
        out=matching_query(root=root,**kw)
        assert not out["ok"] and out["error_kind"]=="bad_input",kw
    assert "secret-surface" not in str(matching_query("status",root=root,surface="secret-surface"))
    assert matching_query("add",root=root)["error_kind"]=="bad_input"

def test_surface_alias(tmp_path):
    root=str(tmp_path)
    assert matching_query("add",root=root,surface="mentoring",text="m1 | Mentor | python")["ok"]
    assert matching_query("candidates",root=root,surface="learning")["total"]==1
    assert matching_query("candidates",root=root,surface="gig")["total"]==0

def test_corrupt_store_unavailable(tmp_path):
    d=tmp_path/"matching";d.mkdir();f=d/"batches.db";f.write_bytes(b"not sqlite at all.....")
    out=matching_query("status",root=str(tmp_path))
    assert not out["ok"] and out["error_kind"]=="unavailable"
    assert f.read_bytes().startswith(b"not sqlite")

def test_symlink_refused(tmp_path):
    real=tmp_path/"real";real.mkdir();link=tmp_path/"link";link.symlink_to(real)
    out=matching_query("status",root=str(link))
    assert not out["ok"] and out["error_kind"]=="refused"

def test_rank_run(tmp_path):
    root=str(tmp_path)
    assert matching_query("rank",root=root,text="proposer alice c1,c2")["ok"]
    assert matching_query("rank",root=root,text="reviewer c1 alice")["ok"]
    assert matching_query("rank",root=root,text="reviewer c2 alice")["ok"]
    out=matching_query("run",root=root)
    assert out["ok"] and "alice" in out["reply"]
