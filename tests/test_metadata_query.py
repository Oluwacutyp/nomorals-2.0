"""Wave 135: metadata_query composition over the offline
forensics organ (EXIF/PNG/PDF/OOXML/audio/email/ZIP) plus the
/v1/devon/metadata endpoint. Fixtures are built in-test; no
network, no second parser."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
import zipfile
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools import metadata as M
from nomorals.tools.metadata import format_metadata_query, metadata_query


def _png() -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + kind + payload
                + b"\x00\x00\x00\x00")

    ihdr = struct.pack(">IIBBBBB", 4, 3, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"tEXt", b"Title\x00Sunrise")
            + chunk(b"tEXt", b"Author\x00Devon")
            + chunk(b"IEND", b""))


def _jpeg() -> bytes:
    jfif = b"JFIF\x00\x01\x02\x01\x00\x72\x00\x72\x00\x00"
    return (b"\xff\xd8\xff\xe0" + struct.pack(">H", len(jfif) + 2)
            + jfif + b"\xff\xd9")


def _pdf() -> bytes:
    return (b"%PDF-1.4\n1 0 obj<</Type /Page>>endobj\n"
            b"trailer<</Title (Hello) /Author (Devon)>>\n%%EOF")


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "alpha")
        zf.writestr("b/c.txt", "beta")
    return buf.getvalue()


def _context(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))


def test_home_status_formats_paging_no_repeat():
    for action in ("status", "home"):
        out = metadata_query(action)
        assert out["ok"] and out["action"] == action
        assert "inspect" in out["actions"]
        assert {"jpeg", "png", "pdf", "ooxml", "mp3", "flac",
                "wav", "gif", "email", "zip"} <= set(out["formats"])
        assert "offline local parse" in out["source"]
    page = metadata_query("formats", limit=4, offset=0)
    assert page["ok"] and page["count"] == 4 and page["has_more"]
    rest = metadata_query("formats", limit=50, offset=4)
    names = [r["format"] for r in page["formats"] + rest["formats"]]
    assert len(names) == len(set(names)) == page["total"]
    assert rest["has_more"] is False


def test_validation_before_file_or_network_touch(tmp_path):
    assert metadata_query("bogus")["error_kind"] == "bad_input"
    assert metadata_query("inspect")["error_kind"] == "bad_input"
    assert metadata_query("hash", data=b"")["error_kind"] == "bad_input"
    assert metadata_query(
        "inspect", data="not-bytes")["error_kind"] == "bad_input"
    assert metadata_query(
        "inspect", source=42)["error_kind"] == "bad_input"
    for bad in (True, 1.5, "5", None):
        assert metadata_query(
            "formats", limit=bad)["error_kind"] == "bad_input"
    assert metadata_query(
        "fields", data=_png(), offset=-1)["error_kind"] == "bad_input"
    assert metadata_query(
        "fields", data=_png(), limit=0)["error_kind"] == "bad_input"
    missing = metadata_query(
        "inspect", source="nope.png", context=_context(tmp_path),
        limit=True)
    assert missing["error_kind"] == "bad_input"


def test_png_jpeg_inspect_extract_fields_paging():
    png = _png()
    out = metadata_query("inspect", data=png, source="pic.png")
    assert out["ok"] and out["format"] == "PNG"
    assert out["sniff_type"] == "png" and out["bytes"] == len(png)
    assert out["sha256"] == hashlib.sha256(png).hexdigest()
    assert out["truncated"] is False
    assert out["provenance"]["source"] == "pic.png"
    assert "Title" in out["field_names"]
    full = metadata_query("extract", data=png)
    assert full["metadata"]["dimensions"] == "4x3"
    assert full["metadata"]["Title"] == "Sunrise"
    paths = []
    for offset in (0, 2, 4):
        page = metadata_query("fields", data=png, limit=2,
                              offset=offset)
        assert page["ok"] and page["total"] == 6
        paths += [row["path"] for row in page["fields"]]
    assert len(paths) == len(set(paths)) == 6
    assert "Author" in paths
    jpg = metadata_query("extract", data=_jpeg())
    assert jpg["ok"] and jpg["format"] == "JPEG"
    assert jpg["metadata"]["dpi"] == (114, 114)
    assert jpg["metadata"]["jif_version"] == "1.2"


def test_pdf_zip_inspect_and_fields():
    pdf = metadata_query("extract", data=_pdf())
    assert pdf["ok"] and pdf["format"] == "PDF"
    assert pdf["metadata"]["pages"] == 1
    assert pdf["metadata"]["info"]["Title"] == "Hello"
    fields = metadata_query("fields", data=_pdf(), limit=50)
    by_path = {row["path"]: row["value"] for row in fields["fields"]}
    assert by_path["info.Author"] == "Devon"
    assert by_path["encrypted"] is False
    zipped = metadata_query("inspect", data=_zip(), source="x.zip")
    assert zipped["ok"] and zipped["format"] == "ZIP"
    assert "entries" in zipped["field_names"]
    zfields = metadata_query("fields", data=_zip(), limit=2, offset=1)
    assert zfields["ok"] and zfields["count"] == 2
    assert zfields["fields"][0]["path"] == "entries"
    assert zfields["fields"][0]["value"] == 2
    assert zfields["fields"][1]["path"] == "first_entries[0]"


def test_hash_from_data_and_source(tmp_path):
    png = _png()
    out = metadata_query("hash", data=png, source="pic.png")
    assert out["ok"] and out["action"] == "hash"
    assert out["sha256"] == hashlib.sha256(png).hexdigest()
    assert out["bytes"] == len(png) and out["format"] == "PNG"
    (tmp_path / "pic.png").write_bytes(png)
    via_source = metadata_query(
        "hash", source="pic.png", context=_context(tmp_path))
    assert via_source["ok"]
    assert via_source["sha256"] == out["sha256"]
    assert via_source["provenance"]["via"].startswith(
        "extract_metadata")
    assert "sniff_type" not in via_source


def test_not_found_bad_input_and_upstream(tmp_path, monkeypatch):
    missing = metadata_query(
        "inspect", source="nope.png", context=_context(tmp_path))
    assert missing["ok"] is False
    assert missing["error_kind"] == "not_found"
    escape = metadata_query(
        "inspect", source="../outside.png",
        context=_context(tmp_path))
    assert escape["error_kind"] == "bad_input"
    corrupt = metadata_query("inspect", data=b"PK\x03\x04junk")
    assert corrupt["ok"] and corrupt["format"] == "ZIP"
    assert corrupt["error"]
    monkeypatch.setattr(
        M, "extract_metadata",
        lambda context, source: (_ for _ in ()).throw(
            RuntimeError("boom upstream")))
    failed = metadata_query("inspect", source="https://x.test/a.png")
    assert failed["ok"] is False
    assert failed["error_kind"] == "upstream"


def test_format_plain_words_and_endpoint(tmp_path, monkeypatch):
    home = format_metadata_query(metadata_query("home"))
    assert "Metadata ready" in home and "png" in home
    text = format_metadata_query(
        metadata_query("fields", data=_png(), limit=50))
    assert "Title: Sunrise" in text and "GPS" not in text
    assert format_metadata_query(
        metadata_query("bogus")).startswith("metadata: unknown")
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "pic.png").write_bytes(_png())
    service = object.__new__(DevonEndpoints)

    def call(method, query=None, body=None):
        request = SimpleNamespace(
            query=query or {}, json=lambda: body or {},
            handler=SimpleNamespace(command=method))
        status, _ctype, raw = service.h_devon_metadata(request)
        return status, json.loads(raw)

    status, out = call("GET", {"action": "formats", "limit": "3"})
    assert status == 200 and out["count"] == 3
    status, out = call("GET", {"source": "pic.png"})
    assert status == 200 and out["action"] == "inspect"
    assert out["format"] == "PNG"
    status, out = call("POST", body={
        "action": "hash",
        "data_b64": base64.b64encode(_pdf()).decode(),
        "source": "doc.pdf"})
    assert status == 200 and out["format"] == "PDF"
    for method, query, body, code in (
            ("GET", {"data_b64": "AAAA"}, None, 400),
            ("GET", {"action": "bogus"}, None, 400),
            ("GET", {"source": "nope.png"}, None, 404),
            ("POST", None, {"action": "inspect"}, 400),
            ("POST", None, {"action": "hash",
                            "data_b64": "!!!"}, 400),
            ("POST", None, {"action": "formats", "limit": True}, 400)):
        with pytest.raises(HttpError) as caught:
            call(method, query, body)
        assert caught.value.status == code
