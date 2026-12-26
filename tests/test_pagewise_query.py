"""Wave 177: pagewise parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.documents.pagewise import extract_page_texts, pdf_info
from nomorals.tools.pagewise import format_pagewise_query, pagewise_query
from tests.test_gapfix_pagewise import make_pdf


def _ctx(tmp_path):
    home = tmp_path / "home"
    ws = home / "workspace"
    ws.mkdir(parents=True)
    (ws / "a.pdf").write_bytes(make_pdf(["Alpha", "Beta", "Gamma"]))
    (ws / "b.pdf").write_bytes(make_pdf(["Delta", "Epsilon"]))
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(home)), memory=None), ws


def test_catalogue_paged_nothing_created(tmp_path):
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path / "home")),
        memory=None)
    seen = []
    for offset in range(0, 29, 7):
        out = pagewise_query("actions", context=ctx, limit=7,
                             offset=offset)
        assert out["ok"] and out["total"] == 29
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 29
    assert "merge" in out["post_only"]
    assert "info" not in out["post_only"]
    assert not (tmp_path / "home").exists()
    levels = pagewise_query("levels", context=ctx, limit=3, offset=6)
    assert levels["total"] == 8 and levels["count"] == 2
    pos = pagewise_query("positions", context=ctx, limit=3, offset=6)
    assert pos["total"] == 7 and pos["count"] == 1
    assert "pagewise status:" in format_pagewise_query(
        pagewise_query("status", context=ctx, limit=3))
    assert "provenance:" in format_pagewise_query(
        pagewise_query("status", context=ctx))
    assert not pagewise_query("nope", context=ctx)["ok"]
    assert not pagewise_query("actions", context=ctx, limit=True)["ok"]
    assert not pagewise_query("actions", context=ctx, offset=-1)["ok"]
    assert not (tmp_path / "home").exists()


def test_reads_paged_no_repeat_skip(tmp_path):
    ctx, _ws = _ctx(tmp_path)
    info = pagewise_query("info", context=ctx, source="a.pdf")
    assert info["ok"] and info["pages"] == 3
    assert "3 page(s)" in format_pagewise_query(info)
    seen = []
    for offset in range(0, 3, 2):
        out = pagewise_query("pages", context=ctx, source="a.pdf",
                             limit=2, offset=offset)
        assert out["total"] == 3
        assert out["has_more"] is (offset == 0)
        seen += [p["number"] for p in out["pages"]]
    assert seen == [1, 2, 3]
    fonts = pagewise_query("fonts", context=ctx, source="a.pdf")
    assert fonts["ok"] and fonts["total"] >= 1
    assert pagewise_query("images", context=ctx,
                          source="a.pdf")["total"] == 0
    assert pagewise_query("annotations", context=ctx,
                          source="a.pdf")["total"] == 0
    insp = pagewise_query("inspect", context=ctx, source="a.pdf",
                          limit=2)
    assert insp["ok"] and insp["page_count"] == 3
    assert insp["count"] == 2 and insp["has_more"]
    missing = pagewise_query("info", context=ctx, source="ghost.pdf")
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    escape = pagewise_query("info", context=ctx, source="../a.pdf")
    assert not escape["ok"] and escape["error_kind"] == "refused"


def test_write_lifecycle_round_trip(tmp_path):
    ctx, ws = _ctx(tmp_path)
    merged = pagewise_query("merge", context=ctx,
                            sources=["a.pdf", "b.pdf"],
                            output="merged.pdf")
    assert merged["ok"] and merged["pages"] == 5
    texts = extract_page_texts((ws / "merged.pdf").read_bytes())
    assert [t.strip() for t in texts] == [
        "Alpha", "Beta", "Gamma", "Delta", "Epsilon"]
    sel = pagewise_query("select", context=ctx, source="merged.pdf",
                         ranges="2-3,5", output="sel.pdf")
    assert sel["ok"] and sel["pages"] == 3
    dele = pagewise_query("delete", context=ctx, source="a.pdf",
                          pages="2", output="del.pdf")
    assert dele["ok"] and dele["pages"] == 2
    reo = pagewise_query("reorder", context=ctx, source="a.pdf",
                         order="3,1,2", output="reo.pdf")
    assert reo["ok"]
    assert [t.strip() for t in extract_page_texts(
        (ws / "reo.pdf").read_bytes())] == ["Gamma", "Alpha", "Beta"]
    rot = pagewise_query("rotate", context=ctx, source="a.pdf",
                         pages="1", degrees=90, output="rot.pdf")
    assert rot["ok"] and rot["pages"] == 3
    crop = pagewise_query("crop", context=ctx, source="a.pdf",
                          box="0,0,300,400", output="crop.pdf")
    assert crop["ok"]
    stamp = pagewise_query("stamp", context=ctx, source="a.pdf",
                           text="Page {n} of {total}",
                           output="stamp.pdf")
    assert stamp["ok"]
    comp = pagewise_query("compress", context=ctx, source="a.pdf",
                          output="comp.pdf")
    assert comp["ok"] and comp["pages"] == 3
    rep = pagewise_query("repair", context=ctx, source="a.pdf",
                         output="rep.pdf")
    assert rep["ok"] and rep["pages"] == 3
    # original never clobbered
    before = (ws / "a.pdf").read_bytes()
    same = pagewise_query("compress", context=ctx, source="a.pdf",
                          output="a.pdf")
    assert not same["ok"] and same["error_kind"] == "refused"
    assert (ws / "a.pdf").read_bytes() == before


def test_protect_unlock_archive_metadata_annotate(tmp_path):
    ctx, ws = _ctx(tmp_path)
    prot = pagewise_query("protect", context=ctx, source="a.pdf",
                          password="s3cret", output="locked.pdf")
    assert prot["ok"] and "s3cret" not in json.dumps(prot)
    assert pdf_info((ws / "locked.pdf").read_bytes())["encrypted"]
    unl = pagewise_query("unlock", context=ctx, source="locked.pdf",
                         password="s3cret", output="open.pdf")
    assert unl["ok"] and unl["pages"] == 3
    assert not pdf_info((ws / "open.pdf").read_bytes())["encrypted"]
    arch = pagewise_query("archive", context=ctx, source="a.pdf",
                          level="2u", output="arch.pdf")
    assert arch["ok"]
    data = (ws / "arch.pdf").read_bytes()
    assert b"<pdfaid:part>2" in data
    assert b"<pdfaid:conformance>U" in data
    meta = pagewise_query("metadata", context=ctx, source="a.pdf",
                          title="My Doc", author="Ada",
                          output="meta.pdf")
    assert meta["ok"] and meta["title"] == "My Doc"
    assert meta["prefix_preserved"]
    ann = pagewise_query("annotate", context=ctx, source="a.pdf",
                         text="check this", page=2,
                         output="ann.pdf")
    assert ann["ok"] and ann["annotations"] == 1
    notes = pagewise_query("annotations", context=ctx,
                           source="ann.pdf")
    assert notes["total"] == 1


def test_scan_sign(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    import io
    ctx, ws = _ctx(tmp_path)
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, format="JPEG")
    (ws / "sig.jpg").write_bytes(buf.getvalue())
    scan = pagewise_query("scan", context=ctx, images=["sig.jpg"],
                          output="scan.pdf")
    assert scan["ok"] and scan["pages"] == 1
    sign = pagewise_query("sign", context=ctx, source="a.pdf",
                          images=["sig.jpg"], page=1,
                          rect="400,700,120,40", output="signed.pdf")
    assert sign["ok"] and sign["pages"] == 3


def test_garbage_rejected_before_touch(tmp_path):
    ctx, ws = _ctx(tmp_path)
    bad = [
        ("crop", dict(source="a.pdf", output="x.pdf",
                      box="0,0,nan,9")),
        ("crop", dict(source="a.pdf", output="x.pdf",
                      box="100,100,10,10")),
        ("archive", dict(source="a.pdf", output="x.pdf",
                         level="9z")),
        ("rotate", dict(source="a.pdf", output="x.pdf", degrees=45)),
        ("rotate", dict(source="a.pdf", output="x.pdf",
                        degrees=True)),
        ("stamp", dict(source="a.pdf", output="x.pdf", text="hi",
                       position="middle-ish")),
        ("reorder", dict(source="a.pdf", output="x.pdf",
                         order="1,1,2")),
        ("select", dict(source="a.pdf", output="x.pdf",
                        ranges="banana")),
        ("delete", dict(source="a.pdf", output="x.pdf", pages="all")),
        ("protect", dict(source="a.pdf", output="x.pdf")),
        ("merge", dict(sources="a.pdf", output="x.pdf")),
        ("merge", dict(sources=["a.pdf"], output="x.txt")),
        ("sign", dict(source="a.pdf", output="x.pdf",
                      images=["sig.jpg"], rect="0,0,-5,10")),
        ("info", dict(source=123)),
    ]
    for act, kw in bad:
        out = pagewise_query(act, context=ctx, **kw)
        assert not out["ok"], (act, kw, out)
        assert out["error_kind"] in ("bad_input", "not_found",
                                     "refused"), (act, out)
    assert not (ws / "x.pdf").exists()


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    ctx, ws = _ctx(tmp_path)
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, payload = ep.h_devon_pagewise(
        req("GET", {"action": "actions", "limit": "5",
                    "offset": "5"}))
    assert status == 200
    body = json.loads(payload)
    assert body["total"] == 29 and body["count"] == 5
    status, _ct, payload = ep.h_devon_pagewise(
        req("GET", {"action": "info", "source": "a.pdf"}))
    assert json.loads(payload)["pages"] == 3
    with pytest.raises(HttpError) as exc:
        ep.h_devon_pagewise(req("GET", {"action": "merge"}))
    assert exc.value.status == 400
    status, _ct, payload = ep.h_devon_pagewise(req("POST", body={
        "action": "merge", "sources": ["a.pdf", "b.pdf"],
        "output": "m.pdf"}))
    assert status == 200 and json.loads(payload)["pages"] == 5
    assert (ws / "m.pdf").is_file()
    with pytest.raises(HttpError) as exc:
        ep.h_devon_pagewise(req("POST", body={
            "action": "info", "source": "ghost.pdf"}))
    assert exc.value.status == 404
