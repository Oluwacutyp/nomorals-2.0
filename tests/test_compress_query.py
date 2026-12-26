"""Wave 136: compress_query + /v1/devon/compress. Local fixtures only."""
import zipfile
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.compress import compress_query, format_compress_query


def ctx(tmp): return SimpleNamespace(settings=SimpleNamespace(workspace_dir=str(tmp)))

def test_home_status_strategies_paging():
    for a in ("status","home"):
        out=compress_query(a); assert out["ok"] and "compress" in out["actions"]
        assert "ffmpeg-video" in out["strategies"]
    p=compress_query("strategies",limit=2); r=compress_query("strategies",limit=2,offset=2)
    names=[x["strategy"] for x in p["strategies"]+r["strategies"]]
    assert len(names)==len(set(names))==p["total"]==3 and r["has_more"] is False
    assert "ffmpeg" in format_compress_query(compress_query("status"))

def test_validation_before_touch(tmp_path):
    assert compress_query("bogus")["error_kind"]=="bad_input"
    assert compress_query("plan")["error_kind"]=="bad_input"
    assert compress_query("strategies",limit=True)["error_kind"]=="bad_input"
    assert compress_query("compress",source="x.txt",video_crf=99)["error_kind"]=="bad_input"
    assert compress_query("compress",source="x.txt",video_preset="warp")["error_kind"]=="bad_input"
    assert compress_query("compress",source="x.txt",audio_bitrate="loud")["error_kind"]=="bad_input"
    assert compress_query("plan",source="../escape.txt",context=ctx(tmp_path))["error_kind"]=="bad_input"

def test_plan_and_missing(tmp_path):
    (tmp_path/"a.txt").write_text("hello "*100)
    out=compress_query("plan",source="a.txt",context=ctx(tmp_path))
    assert out["ok"] and out["strategy"]=="zip-deflate" and out["original_bytes"]==600
    assert not (tmp_path/"a.compressed.zip").exists()
    assert compress_query("plan",source="nope.txt",context=ctx(tmp_path))["error_kind"]=="not_found"

def test_compress_zip_output_is_zip_and_original_kept(tmp_path):
    src=tmp_path/"big.txt"; src.write_text("devon "*5000)
    out=compress_query("compress",source="big.txt",context=ctx(tmp_path))
    assert out["ok"] and out["method"]=="zip" and out["path"].endswith(".compressed.zip")
    assert out["new_bytes"]<out["original_bytes"] and src.exists()
    with zipfile.ZipFile(out["path"]) as zf: assert zf.namelist()==["big.txt"]
    assert "Compressed via zip" in format_compress_query(out)

def test_already_compressed_honest_unavailable(tmp_path):
    (tmp_path/"p.png").write_bytes(b"\x89PNG"+b"x"*100)
    out=compress_query("compress",source="p.png",context=ctx(tmp_path))
    assert not out["ok"] and out["error_kind"]=="unavailable" and "already compressed" in out["error"]
    plan=compress_query("plan",source="p.png",context=ctx(tmp_path))
    assert plan["strategy"]=="none-already-compressed"

def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method), query=query or {}, json=lambda: body or {})

def test_endpoint_get_reads_and_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path)); (tmp_path/"workspace").mkdir()
    (tmp_path/"workspace"/"a.txt").write_text("hello "*1000)
    ep=DevonEndpoints.__new__(DevonEndpoints)
    status,_,body=ep.h_devon_compress(_req("GET",{"action":"strategies","limit":"2"}))
    assert status==200 and b"ffmpeg-video" in body
    with pytest.raises(HttpError) as e: ep.h_devon_compress(_req("GET",{"action":"compress","source":"a.txt"}))
    assert e.value.status==400
    status,_,body=ep.h_devon_compress(_req("POST",body={"action":"compress","source":"a.txt"}))
    assert status==200 and b".compressed.zip" in body

def test_endpoint_error_kinds(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path)); (tmp_path/"workspace").mkdir()
    ep=DevonEndpoints.__new__(DevonEndpoints)
    with pytest.raises(HttpError) as e: ep.h_devon_compress(_req("GET",{"action":"plan","source":"nope.txt"}))
    assert e.value.status==404
    with pytest.raises(HttpError) as e: ep.h_devon_compress(_req("GET",{"action":"strategies","limit":"x"}))
    assert e.value.status==400
