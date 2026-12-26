"""Wave 236: careers parity query."""
import json
from pathlib import Path
import pytest
from nomorals.careers.query import careers_is_write, careers_query, format_careers_query
from nomorals.careers.store import Application, CareerError, CareerStore

@pytest.fixture()
def path(tmp_path): return str(tmp_path/"careers"/"applications.json")

def test_reads_create_nothing_and_status(path):
    out=careers_query("status",path=path)
    assert out["ok"] and out["count"]==0 and not Path(path).exists()
    assert careers_is_write("add") and careers_is_write("export") and not careers_is_write("list")

def test_add_list_search_page_move_note(path):
    a=careers_query("add",path=path,company="Acme",role="Engineer",source="referral")
    assert a["ok"],a
    careers_query("add",path=path,company="Globex",role="Designer")
    page=careers_query("list",path=path,limit=1,offset=1)
    assert page["total"]==2 and len(page["applications"])==1 and not page["has_more"]
    found=careers_query("search",path=path,query="acme")
    assert found["applications"][0]["company"]=="Acme"
    moved=careers_query("move",path=path,ref="Acme",stage="applied",note="sent")
    assert moved["application"]["stage"]=="applied"
    noted=careers_query("note",path=path,ref="Acme",text="follow up")
    assert noted["application"]["notes"][-1]["text"]=="follow up"
    assert "Acme" in format_careers_query(careers_query("board",path=path))

def test_garbage_named_before_touch(path):
    for kw in ({"action":1},{"action":"nope"},{"action":"list","include_closed":"false"},
               {"action":"list","limit":0},{"action":"add","company":1,"role":"x"},
               {"action":"add_many","rows":"x"},{"action":"move","ref":"x","stage":"bogus"},
               {"action":"list","bogus":1}):
        out=careers_query(path=path,**kw)
        assert not out["ok"] and out["error_kind"]=="bad_input",kw
    assert not Path(path).exists()

def test_unknown_ref_not_found_no_echo(path):
    careers_query("add",path=path,company="Acme",role="Engineer")
    out=careers_query("move",path=path,ref="secret-ref-xyz",stage="applied")
    assert not out["ok"] and out["error_kind"]=="not_found"
    assert "secret-ref-xyz" not in out["error"]

def test_export_import_roundtrip_and_dedupe(path,tmp_path):
    careers_query("add",path=path,company="Acme",role="Engineer")
    exp=careers_query("export",path=path,format="json")
    other=str(tmp_path/"other.json")
    imp=careers_query("import",path=other,rows=exp["applications"])
    assert imp["ok"] and len(imp["added"])==1
    again=careers_query("import",path=other,rows=exp["applications"],dedupe=True)
    assert again["skipped_duplicates"]
    bad=careers_query("import",path=other,rows=exp["applications"],dedupe="false")
    assert not bad["ok"]

def test_corrupt_store_unavailable_never_emptied(path):
    p=Path(path); p.parent.mkdir(parents=True); p.write_text("{nope")
    out=careers_query("list",path=path)
    assert not out["ok"] and out["error_kind"] in ("unavailable","bad_input","upstream")
    assert (p.parent/"applications.json.corrupt").read_text()=="{nope"

def test_symlink_refused(path,tmp_path):
    target=tmp_path/"real.json"; target.write_text("{}")
    link=tmp_path/"link.json"; link.symlink_to(target)
    out=careers_query("list",path=str(link))
    assert not out["ok"] and out["error_kind"]=="refused"

def test_store_strict_siblings(tmp_path):
    with pytest.raises(CareerError):
        Application(id="x",company="A",role="R",stage="bogus")
    with pytest.raises(CareerError):
        Application.from_dict({"id":"x","company":1,"role":"R"})
    store=CareerStore(tmp_path/"s.json")
    with pytest.raises(CareerError): store.add(1,"R")  # type: ignore[arg-type]
    with pytest.raises(CareerError): store.list(include_closed="false")  # type: ignore[arg-type]
    app=store.add("Acme","Engineer")
    with pytest.raises(CareerError): store.move(app.id,"bogus-stage")
    doc=store.doctor(); assert "path" not in doc
